"""Tests for the batch endpoints."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models import (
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

    response = client.get("/api/v1/batches")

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

    response = client.get("/api/v1/batches", params={"page": 2})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [
        batches[20].id
    ]


def test_list_batches_derives_name_from_file_name(
    session: Session, client: TestClient
) -> None:
    _add_batch(session, "planning_editorial.xlsx")

    response = client.get("/api/v1/batches")

    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "Planning_editorial"


def test_list_batches_lowercases_every_letter_after_the_first(
    session: Session, client: TestClient
) -> None:
    _add_batch(session, "Taches_Janvier.xlsx")

    response = client.get("/api/v1/batches")

    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "Taches_janvier"


def test_list_batches_searches_file_name_case_insensitively(
    session: Session, client: TestClient
) -> None:
    janvier = _add_batch(session, "Taches_Janvier.xlsx")
    _add_batch(session, "themes_fevrier.xlsx")

    response = client.get("/api/v1/batches", params={"search": "JANVIER"})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [janvier.id]


def test_list_batches_treats_wildcards_as_literal_text(
    session: Session, client: TestClient
) -> None:
    literal = _add_batch(session, "rapport_100%.xlsx")
    _add_batch(session, "rapport_100a.xlsx")

    response = client.get("/api/v1/batches", params={"search": "100%"})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [literal.id]


def test_list_batches_rejects_invalid_page(client: TestClient) -> None:
    assert client.get("/api/v1/batches", params={"page": 0}).status_code == 422


def test_get_batch_returns_prompt_template(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, "lot.xlsx", prompt_template="Modèle de prompt")

    response = client.get(f"/api/v1/batches/{batch.id}")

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
    response = client.get("/api/v1/batches/999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Batch not found"}


def test_delete_batch_cascades_to_tasks_and_responses(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, "lot.xlsx")
    _add_successful_task(session, batch)

    response = client.delete(f"/api/v1/batches/{batch.id}")

    assert response.status_code == 204
    assert response.content == b""
    session.commit()
    assert session.exec(select(GenerationBatch)).all() == []
    assert session.exec(select(ArticleTask)).all() == []
    assert session.exec(select(ArticleResponse)).all() == []


def test_delete_unknown_batch_returns_404(client: TestClient) -> None:
    response = client.delete("/api/v1/batches/999")

    assert response.status_code == 404


SEPARATOR_BLOCK = "\n".join(["_" * 50] * 3)


def _add_response(
    session: Session, task: ArticleTask, content: str
) -> ArticleResponse:
    assert task.id is not None
    response = ArticleResponse(article_task_id=task.id, content=content)
    session.add(response)
    session.commit()
    return response


def test_download_batch_formats_articles_in_row_order(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, "articles_janvier.xlsx")
    other_batch = _add_batch(session, "articles_fevrier.xlsx")
    first = _add_task(session, batch, row_index=0, status=TaskStatus.SUCCESS)
    _add_task(session, batch, row_index=1, status=TaskStatus.ERROR)
    second = _add_task(session, batch, row_index=2, status=TaskStatus.SUCCESS)
    other = _add_task(
        session, other_batch, row_index=0, status=TaskStatus.SUCCESS
    )
    _add_response(session, first, "Premier article")
    _add_response(session, second, "Deuxième article")
    _add_response(session, other, "Autre lot")

    response = client.get(f"/api/v1/batches/{batch.id}/download")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="Articles_janvier.md"'
    )
    assert response.text == (
        f"Premier article\n\n\n\n{SEPARATOR_BLOCK}\nDeuxième article"
    )


def test_download_batch_without_responses_returns_an_empty_file(
    session: Session, client: TestClient
) -> None:
    batch = _add_batch(session, "lot_vide.xlsx")
    _add_task(session, batch, row_index=0, status=TaskStatus.QUEUED)

    response = client.get(f"/api/v1/batches/{batch.id}/download")

    assert response.status_code == 200
    assert response.content == b""
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="Lot_vide.md"'
    )


def test_download_unknown_batch_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/batches/999/download")

    assert response.status_code == 404
    assert response.json() == {"detail": "Batch not found"}
