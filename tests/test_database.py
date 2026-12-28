"""Tests for the database session dependency."""

from collections.abc import Iterator

import pytest
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

import app.core.database as database
from app.core.database import get_db
from app.models import GenerationBatch


@pytest.fixture
def session_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[sessionmaker[Session]]:
    """Point get_db() at an isolated in-memory database."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    factory = sessionmaker(
        bind=engine,
        class_=Session,
        expire_on_commit=False,
    )
    monkeypatch.setattr(database, "SessionLocal", factory)
    try:
        yield factory
    finally:
        SQLModel.metadata.drop_all(engine)
        engine.dispose()


def test_get_db_commits_on_success(
    session_factory: sessionmaker[Session],
) -> None:
    dependency = get_db()
    session = next(dependency)
    session.add(
        GenerationBatch(
            file_name="ok.xlsx",
            prompt_template="Rédige un article sur {theme}.",
            total_rows=1,
        )
    )

    with pytest.raises(StopIteration):
        next(dependency)

    with session_factory() as check:
        assert len(check.exec(select(GenerationBatch)).all()) == 1


def test_get_db_rolls_back_on_error(
    session_factory: sessionmaker[Session],
) -> None:
    dependency = get_db()
    session = next(dependency)
    session.add(
        GenerationBatch(
            file_name="rollback.xlsx",
            prompt_template="Rédige un article sur {theme}.",
            total_rows=1,
        )
    )

    with pytest.raises(RuntimeError, match="boom"):
        dependency.throw(RuntimeError("boom"))

    with session_factory() as check:
        assert check.exec(select(GenerationBatch)).all() == []
