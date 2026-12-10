"""
FILE OVERVIEW
Database table setup.

One-off script that creates all SQLAlchemy tables (users, vehicles, history)
in Postgres via Base.metadata.create_all(). Run by hand after changing or
adding models. Does not modify existing tables.
"""

from database import Base, engine
from models import User, Vehicle

Base.metadata.create_all(bind=engine)

print("Users table created successfully!")
