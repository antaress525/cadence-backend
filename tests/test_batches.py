"""Tests for the batch endpoints."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from models import (
    ArticleResponse,
    ArticleTask,
    GenerationBatch,
    TaskStatus,
)

PROMPT = "Rédige un article sur {theme}."


def _add_batch(
    session: Session,
    file_name: str,
    *,
    created_at: datetime | None = None,
    prompt_template: str = PROMPT,
) -> GenerationBatch:
    moment = created_at or datetime.now(UTC)
    batch = GenerationBatch(
        file_name=file_name,
        prompt_template=prompt_template,
        created_at=moment,
        updated_at=moment,
    )
    session.add(batch)
    session.commit()
    return batch


def _add_task(
    session: Session,
    batch: GenerationBatch,
    *,
    row_index: int,
    status: TaskStatus,
) -> ArticleTask:
    assert batch.id is not None
    task = ArticleTask(
        generation_batch_id=batch.id,
        row_index=row_index,
        theme=f"Thème {row_index}",
        status=status,
    )
    session.add(task)
    session.commit()
    return task


def _add_successful_task(
    session: Session, batch: GenerationBatch
) -> ArticleTask:
    task = _add_task(session, batch, row_index=0, status=TaskStatus.SUCCESS)
    assert task.id is not None
    session.add(ArticleResponse(article_task_id=task.id, content="Contenu"))
    session.commit()
    return task


def test_list_batches_paginates_newest_first(
    session: Session, client: TestClient
) -> None:
    now = datetime.now(UTC)
    batches = [
        _add_batch(
            session,
            f"lot_{index:02d}.xlsx",
            created_at=now - timedelta(minutes=index),
        )
        for index in range(21)
    ]

    response = client.get("/batches")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 21
    assert payload["page"] == 1
    assert payload["pages"] == 2
    assert "page_size" not in payload
    assert [item["id"] for item in payload["items"]] == [
        batch.id for batch in batches[:20]
    ]
    assert payload["items"][0]["name"] == "Lot_00"
    assert "prompt_template" not in payload["items"][0]

    response = client.get("/batches", params={"page": 2})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [
        batches[20].id
    ]


def test_list_batches_derives_name_from_file_name(
    session: Session, client: TestClient
) -> None:
    _add_batch(session, "planning_editorial.xlsx")

    response = client.get("/batches")

    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "Planning_editorial"


def test_list_batches_lowercases_every_letter_after_the_first(
    session: Session, client: TestClient
) -> None:
    _add_batch(session, "Taches_Janvier.xlsx")

    response = client.get("/batches")

    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "Taches_janvier"


def test_list_batches_searches_file_name_case_insensitively(
    session: Session, client: TestClient
) -> None:
    janvier = _add_batch(session, "Taches_Janvier.xlsx")
    _add_batch(session, "themes_fevrier.xlsx")

    response = client.get("/batches", params={"search": "JANVIER"})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [janvier.id]


def test_list_batches_treats_wildcards_as_literal_text(
    session: Session, client: TestClient
) -> None:
    literal = _add_batch(session, "rapport_100%.xlsx")
    _add_batch(session, "rapport_100a.xlsx")

    response = client.get("/batches", params={"search": "100%"})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [literal.id]


def test_list_batches_rejects_invalid_page(client: TestClient) -> None:
    assert client.get("/batches", params={"page": 0}).status_code == 422


def test_get_batch_returns_prompt_template(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, "lot.xlsx", prompt_template="Modèle de prompt")

    response = client.get(f"/batches/{batch.id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == batch.id
    assert payload["file_name"] == "lot.xlsx"
    assert payload["name"] == "Lot"
    assert payload["prompt_template"] == "Modèle de prompt"
    assert payload["created_at"] == "just now"
    assert payload["updated_at"] == "just now"
    assert payload["finished_at"] is None


def test_get_unknown_batch_returns_404(client: TestClient) -> None:
    response = client.get("/batches/999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Batch not found"}


def test_delete_batch_cascades_to_tasks_and_responses(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, "lot.xlsx")
    _add_successful_task(session, batch)

    response = client.delete(f"/batches/{batch.id}")

    assert response.status_code == 204
    assert response.content == b""
    session.commit()
    assert session.exec(select(GenerationBatch)).all() == []
    assert session.exec(select(ArticleTask)).all() == []
    assert session.exec(select(ArticleResponse)).all() == []


def test_delete_unknown_batch_returns_404(client: TestClient) -> None:
    response = client.delete("/batches/999")

    assert response.status_code == 404
