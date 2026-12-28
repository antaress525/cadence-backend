"""Tests for the batch task endpoints."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models import (
    ArticleResponse,
    ArticleTask,
    GenerationBatch,
    TaskStatus,
)


def _add_batch(
    session: Session, file_name: str = "lot.xlsx"
) -> GenerationBatch:
    batch = GenerationBatch(
        file_name=file_name,
        prompt_template="Rédige un article sur {theme}.",
    )
    session.add(batch)
    session.commit()
    return batch


def _add_task(
    session: Session,
    batch: GenerationBatch,
    *,
    row_index: int,
    theme: str,
    status: TaskStatus,
) -> ArticleTask:
    assert batch.id is not None
    moment = datetime.now(UTC)
    task = ArticleTask(
        generation_batch_id=batch.id,
        row_index=row_index,
        theme=theme,
        status=status,
        created_at=moment,
        updated_at=moment,
    )
    session.add(task)
    session.commit()
    return task


def test_list_batch_tasks_returns_only_that_batch_in_row_order(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, "lot_1.xlsx")
    other_batch = _add_batch(session, "lot_2.xlsx")
    second = _add_task(
        session,
        batch,
        row_index=1,
        theme="Deuxième",
        status=TaskStatus.SUCCESS,
    )
    first = _add_task(
        session,
        batch,
        row_index=0,
        theme="Premier",
        status=TaskStatus.ERROR,
    )
    third = _add_task(
        session,
        batch,
        row_index=2,
        theme="Troisième",
        status=TaskStatus.QUEUED,
    )
    _add_task(
        session,
        other_batch,
        row_index=0,
        theme="Autre lot",
        status=TaskStatus.SUCCESS,
    )

    response = client.get(f"/api/v1/batches/{batch.id}/tasks")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["page"] == 1
    assert payload["pages"] == 1
    assert "page_size" not in payload
    assert [task["id"] for task in payload["items"]] == [
        first.id,
        second.id,
        third.id,
    ]
    assert [task["row_index"] for task in payload["items"]] == [0, 1, 2]
    assert payload["items"][0]["created_at"] == "just now"
    assert payload["items"][0]["updated_at"] == "just now"


def test_list_batch_tasks_includes_the_generated_response(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)
    generated = _add_task(
        session,
        batch,
        row_index=0,
        theme="Réussi",
        status=TaskStatus.SUCCESS,
    )
    _add_task(
        session,
        batch,
        row_index=1,
        theme="En attente",
        status=TaskStatus.QUEUED,
    )
    assert generated.id is not None
    moment = datetime.now(UTC)
    article = ArticleResponse(
        article_task_id=generated.id,
        content="Un article complet sur le sujet.",
        created_at=moment,
    )
    session.add(article)
    session.commit()

    response = client.get(f"/api/v1/batches/{batch.id}/tasks")

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"][0]["response"] == {
        "id": article.id,
        "content": "Un article complet sur le sujet.",
        "created_at": "just now",
        "word_count": 6,
    }
    assert payload["items"][1]["response"] is None


def test_list_batch_tasks_paginates(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)
    tasks = [
        _add_task(
            session,
            batch,
            row_index=row_index,
            theme=f"Thème {row_index}",
            status=TaskStatus.QUEUED,
        )
        for row_index in range(21)
    ]

    response = client.get(f"/api/v1/batches/{batch.id}/tasks")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 21
    assert payload["page"] == 1
    assert payload["pages"] == 2
    assert [task["id"] for task in payload["items"]] == [
        task.id for task in tasks[:20]
    ]

    response = client.get(
        f"/api/v1/batches/{batch.id}/tasks", params={"page": 2}
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["page"] == 2
    assert [task["id"] for task in payload["items"]] == [tasks[20].id]


def test_list_batch_tasks_searches_theme_case_insensitively(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)
    target = _add_task(
        session,
        batch,
        row_index=0,
        theme="La cybersécurité pour les PME",
        status=TaskStatus.QUEUED,
    )
    _add_task(
        session,
        batch,
        row_index=1,
        theme="Le télétravail hybride",
        status=TaskStatus.QUEUED,
    )

    response = client.get(
        f"/api/v1/batches/{batch.id}/tasks", params={"search": "CYBER"}
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert [task["id"] for task in payload["items"]] == [target.id]


def test_list_batch_tasks_treats_wildcards_as_literal_text(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)
    target = _add_task(
        session,
        batch,
        row_index=0,
        theme="Croissance de 100%",
        status=TaskStatus.QUEUED,
    )
    _add_task(
        session,
        batch,
        row_index=1,
        theme="Croissance de 100x",
        status=TaskStatus.QUEUED,
    )

    response = client.get(
        f"/api/v1/batches/{batch.id}/tasks", params={"search": "100%"}
    )

    assert response.status_code == 200
    payload = response.json()
    assert [task["id"] for task in payload["items"]] == [target.id]


def test_list_batch_tasks_filters_by_status(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)
    _add_task(
        session,
        batch,
        row_index=0,
        theme="Réussi",
        status=TaskStatus.SUCCESS,
    )
    failed = _add_task(
        session,
        batch,
        row_index=1,
        theme="Échoué",
        status=TaskStatus.ERROR,
    )
    _add_task(
        session,
        batch,
        row_index=2,
        theme="En cours",
        status=TaskStatus.RUNNING,
    )

    response = client.get(
        f"/api/v1/batches/{batch.id}/tasks", params={"status": "ERROR"}
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert [task["id"] for task in payload["items"]] == [failed.id]


def test_list_batch_tasks_combines_search_and_status(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)
    _add_task(
        session,
        batch,
        row_index=0,
        theme="Cybersécurité réussie",
        status=TaskStatus.SUCCESS,
    )
    target = _add_task(
        session,
        batch,
        row_index=1,
        theme="Cybersécurité échouée",
        status=TaskStatus.ERROR,
    )
    _add_task(
        session,
        batch,
        row_index=2,
        theme="Télétravail échoué",
        status=TaskStatus.ERROR,
    )

    response = client.get(
        f"/api/v1/batches/{batch.id}/tasks",
        params={"search": "cyber", "status": "ERROR"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert [task["id"] for task in payload["items"]] == [target.id]


def test_list_batch_tasks_rejects_invalid_parameters(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)

    response = client.get(
        f"/api/v1/batches/{batch.id}/tasks", params={"page": 0}
    )
    assert response.status_code == 422

    response = client.get(
        f"/api/v1/batches/{batch.id}/tasks", params={"status": "UNKNOWN"}
    )
    assert response.status_code == 422


def test_list_batch_tasks_on_empty_batch(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session)

    response = client.get(f"/api/v1/batches/{batch.id}/tasks")

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "total": 0,
        "page": 1,
        "pages": 0,
    }


def test_list_tasks_unknown_batch_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/batches/999/tasks")

    assert response.status_code == 404
    assert response.json() == {"detail": "Batch not found"}
