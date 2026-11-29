from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from database import SessionLocal, Base, engine
from models import User
from rule_engine.graph import diagnose, load_graph
import firebase_admin
from firebase_admin import credentials, auth
from decode_scan import decode_scan, InvalidScan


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

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.post("/captures")
def receive_capture(capture: dict):
    global latest_capture, latest_diagnosis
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

#Scan endpoint for OBD-II scan data
@app.post("/scans")
def receive_scan(payload: dict):
    try:
        return decode_scan(payload)
    except InvalidScan as e:
        raise HTTPException(status_code=422, detail=str(e))


#Authenticate token
def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    id_token = credentials.credentials

    try:
        decoded_token = auth.verify_id_token(id_token)
        return decoded_token
    
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


@app.post("/users")
def create_user(user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    firebase_uid = user["uid"]
    #Remove if not using username
    username = user.get("username")
    email = user["email"]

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

#@app.post("/captures")
#@app.get("/captures/{capture_id}")
#@app.patch("/captures/{capture_id}")
#@app.delete("/captures/{capture_id}")
