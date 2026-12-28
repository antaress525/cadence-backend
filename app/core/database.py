import os
from collections.abc import Generator
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import Session, SQLModel, create_engine

# Load variables from .env (existing environment variables take precedence).
load_dotenv()

DATABASE_URL = os.getenv("CADENCE_DATABASE_URL", "sqlite:///./cadence.db")


def _build_engine(url: str) -> Engine:
    connect_args = (
        {"check_same_thread": False} if url.startswith("sqlite") else {}
    )
    engine = create_engine(url, connect_args=connect_args)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = _build_engine(DATABASE_URL)

SessionLocal = sessionmaker(
    bind=engine, class_=Session, expire_on_commit=False
)


def get_db() -> Generator[Session, None, None]:
    """Yield a session, committing on success and rolling back on error."""
    with SessionLocal() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


SessionDep = Annotated[Session, Depends(get_db)]


def init_db() -> None:
    """Create missing tables.

    Imports the models for their registration side effect. Replace this with
    migrations once the schema starts evolving.
    """
    import app.models  # noqa: F401

    SQLModel.metadata.create_all(engine)
