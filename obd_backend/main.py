from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from database import SessionLocal, Base, engine
from models import User
from rule_engine.graph import diagnose, load_graph

import firebase_admin
from firebase_admin import credentials, auth

from decode_scan import decode_scan, InvalidScan
from obd_service import scan_vehicle


app = FastAPI()


Base.metadata.create_all(bind=engine)
graph = load_graph()
latest_capture = None
latest_diagnosis = None

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

#Need firebase-service-account.json
#Don't commit this file
cred = credentials.Certificate("firebase-service-account.json")
firebase_admin.initialize_app(cred)

security = HTTPBearer()


# ---------- Request models ----------

class CaptureSession(BaseModel):
    model_config = ConfigDict(extra="allow")
    session_id: str
    vehicle: str


class Capture(BaseModel):
    model_config = ConfigDict(extra="allow")  # keeps supported_pids, dtcs, etc.
    session: CaptureSession
    readings: list


class ScanPayload(BaseModel):
    protocol: str
    scannedAt: str | None = None
    results: dict[str, str]


# ---------- Dependencies ----------

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


#Authenticate token
def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    id_token = credentials.credentials

    try:
        decoded_token = auth.verify_id_token(id_token)
        return decoded_token

    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


# ---------- OBD ----------

@app.post("/obd/scan")
async def scan_obd(user: dict = Depends(get_current_user)):
    try:
        return await run_in_threadpool(scan_vehicle)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

@app.post("/scans")
def receive_scan(payload: ScanPayload):
    descriptions = {
        node_id: node["description"]
        for node_id, node in graph["nodes"].items()
        if node["type"] == "dtc"
    }
    try:
        return decode_scan(payload.model_dump(), descriptions)
    except InvalidScan as e:
        raise HTTPException(status_code=422, detail=str(e))

@app.post("/captures")
def receive_capture(body: Capture):
    global latest_capture, latest_diagnosis

    capture = body.model_dump()
    session = capture["session"]

    print(
        f"Got capture {session['session_id']} from {session['vehicle']}: {len(capture['readings'])} readings",
        flush=True,
    )

    latest_capture = capture
    latest_diagnosis = diagnose(graph, capture)

    return latest_diagnosis

@app.get("/captures/latest")
def get_latest_capture():
    if latest_capture is None:
        raise HTTPException(status_code=404, detail="No capture data available")

    return latest_capture


@app.get("/diagnosis/latest")
def get_latest_diagnosis():
    if latest_diagnosis is None:
        raise HTTPException(status_code=404, detail="No diagnosis data available")

    return latest_diagnosis

# ---------- Users ----------

@app.post("/users")
def create_user(user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    firebase_uid = user["uid"]

    username = user.get("name")  # Firebase uses "name", not "username"
    email = user.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Account has no email")

    existing_user = db.query(User).filter(User.userid == firebase_uid).first()

    if existing_user:
        return {
            "message": "User already exists",
            "userid": existing_user.userid
        }

    new_user = User(
        userid=firebase_uid,
        username=username,
        email=email
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return {
        "message": "User created successfully",
        "userid": new_user.userid,
    }


@app.delete("/users")
def delete_user(user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    firebase_uid = user["uid"]

    existing_user = db.query(User).filter(User.userid == firebase_uid).first()

    if not existing_user:
        return {
            "message": "User not found",
            "userid": None
        }

    db.delete(existing_user)
    db.commit()

    return {
        "message": "User deleted successfully",
        "userid": existing_user.userid,
    }


#@app.get("/users/{user_id}")
#@app.patch("/users/{user_id}")

#@app.post("/vehicles")
#@app.get("/vehicles/{vehicle_id}")
#@app.patch("/vehicles/{vehicle_id}")
#@app.delete("/vehicles/{vehicle_id}")

#@app.get("/captures/{capture_id}")
#@app.patch("/captures/{capture_id}")
#@app.delete("/captures/{capture_id}")