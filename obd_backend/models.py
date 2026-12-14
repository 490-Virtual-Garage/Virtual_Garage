"""
FILE OVERVIEW
SQLAlchemy models. 
History stores each scanned DTC with its scored causes and live readings.
User and Vehicle are for authentication and ownership. All models inherit from Base, which is created in database.py.
"""

from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from database import Base

class User(Base):
    __tablename__ = "users"

    userid = Column(String, primary_key=True, index=True)
    username = Column(String, unique=True, nullable=True)
    email = Column(String, unique=True, nullable=False, index=True)
    
    #Column for if a user is banned, suspended, etc. Used to whitelist certain users
    is_active = Column(Boolean, default=True, nullable=False)

class History(Base):
    __tablename__ = "history"

    historyid = Column(Integer, primary_key=True, index=True)
    scan_id = Column(String, nullable=False, index=True)  # same value for every row from one scan
    userid = Column(String, ForeignKey("users.userid", ondelete="CASCADE"), nullable=False, index=True)
    dtc = Column(String, nullable=True, index=True)
    description = Column(String, nullable=True)
    status = Column(String, nullable=False)        # "stored" | "pending" | "permanent"
    causes = Column(JSONB, nullable=False)         # scored causes from diagnose(), filtered to this DTC
    pids = Column(JSONB, nullable=True)            # pids/live readings
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class Vehicle(Base):
    __tablename__ = "vehicles"

    vehicleid = Column(Integer, primary_key=True, index=True)
    userid = Column(String, ForeignKey("users.userid", ondelete="CASCADE"), nullable=False, index=True)
    vin = Column(String, nullable=False)
    make = Column(String, nullable=False)
    model = Column(String, nullable=False)
    year = Column(Integer, nullable=False)
