
from pathlib import Path

from sqlalchemy import create_engine, URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker


# Store the database inside the backend folder
BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "orbitguard.db"

DATABASE_URL = URL.create(
    "sqlite+pysqlite",
    database=str(DB_PATH)
)

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False
)


class Base(DeclarativeBase):
    pass


def get_db():
    with SessionLocal() as session:
        yield session
