"""
FILE OVERVIEW
Database connection setup.

Reads DATABASE_URL from .env and creates the SQLAlchemy engine, the
SessionLocal session factory, and the declarative Base that all models
inherit from. Imported by models.py, create_tables.py, and the FastAPI app.
"""

import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is missing from .env")

engine = create_engine(DATABASE_URL)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()
