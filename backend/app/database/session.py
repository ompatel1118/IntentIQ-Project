import os
from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.database.base import Base

DATABASE_URL = os.getenv("INTENTIQ_DATABASE_URL", "sqlite:///./intentiq.db")

if not DATABASE_URL.startswith("sqlite:"):
    raise ValueError("INTENTIQ_DATABASE_URL must use SQLite.")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def initialize_database(target_engine: Engine = engine) -> None:
    """Create tables for the registered models if they do not exist."""
    from app.database import models  # noqa: F401 - registers models with Base.metadata

    Base.metadata.create_all(bind=target_engine)


def check_database_connection(target_engine: Engine = engine) -> bool:
    """Return whether the configured database can answer a simple query."""
    try:
        with target_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False


def get_db() -> Generator[Session, None, None]:
    """Provide a request-scoped session and always close it afterward."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
