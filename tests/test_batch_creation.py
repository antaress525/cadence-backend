"""Tests for creating a batch from an Excel workbook."""

from io import BytesIO
from typing import Any

from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlmodel import Session, col, select

from app.api.v1.batches import MAX_REQUEST_BYTES
from app.models import ArticleTask, BatchStatus, GenerationBatch, TaskStatus

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SKELETON = """Rédige un article de 8 000 caractères minimum.
Rédige l'article sur le thème suivant : XXXXXXXXXXXXXXXXXXXXXXX
Mets les mots clefs en gras."""


def _workbook_bytes(
    rows: list[list[Any]],
    *,
    extra_sheet_rows: list[list[Any]] | None = None,
) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    for row in rows:
        worksheet.append(row)
    if extra_sheet_rows is not None:
        extra = workbook.create_sheet("Autre feuille")
        for row in extra_sheet_rows:
            extra.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _post(
    client: TestClient,
    data: bytes,
    *,
    file_name: str = "taches.xlsx",
    prompt_template: str = SKELETON,
):
    return client.post(
        "/api/v1/batches",
        files={"file": (file_name, data, XLSX)},
        data={"prompt_template": prompt_template},
    )


def test_create_batch_and_tasks_from_first_sheet(
    session: Session, client: TestClient
) -> None:
    data = _workbook_bytes(
        [
            ["Thème A", "Colonne ignorée"],
            [None],
            ["   "],
            ["Thème B"],
        ],
        extra_sheet_rows=[["Thème de la seconde feuille"]],
    )

    response = _post(client, data)

    assert response.status_code == 201
    payload = response.json()
    assert payload["file_name"] == "taches.xlsx"
    assert payload["prompt_template"] == SKELETON
    assert payload["total_rows"] == 2
    assert payload["completed_count"] == 0
    assert payload["failed_count"] == 0
    assert payload["status"] == BatchStatus.PENDING
    assert payload["created_at"] == "just now"
    assert payload["finished_at"] is None

    batch = session.get(GenerationBatch, payload["id"])
    assert batch is not None
    tasks = session.exec(
        select(ArticleTask)
        .where(ArticleTask.generation_batch_id == batch.id)
        .order_by(col(ArticleTask.row_index))
    ).all()
    assert [task.row_index for task in tasks] == [0, 1]
    assert [task.theme for task in tasks] == ["Thème A", "Thème B"]
    assert all(task.status is TaskStatus.QUEUED for task in tasks)


def test_create_batch_creates_one_task_per_row_without_header(
    session: Session, client: TestClient
) -> None:
    data = _workbook_bytes([["Première tâche"], ["Deuxième tâche"]])

    response = _post(client, data)

    assert response.status_code == 201
    assert response.json()["total_rows"] == 2
    assert session.exec(select(ArticleTask)).all() != []


def test_create_batch_rejects_oversized_request(
    session: Session, client: TestClient
) -> None:
    response = _post(client, b"x" * (MAX_REQUEST_BYTES + 1))

    assert response.status_code == 413
    assert session.exec(select(GenerationBatch)).all() == []


def test_create_batch_rejects_multiple_files(
    session: Session, client: TestClient
) -> None:
    data = _workbook_bytes([["Tâche"]])

    response = client.post(
        "/api/v1/batches",
        files=[
            ("file", ("premier.xlsx", data, XLSX)),
            ("file", ("second.xlsx", data, XLSX)),
        ],
        data={"prompt_template": SKELETON},
    )

    assert response.status_code == 400
    assert session.exec(select(GenerationBatch)).all() == []


def test_create_batch_rejects_invalid_workbook(
    session: Session, client: TestClient
) -> None:
    response = _post(client, b"not an Excel file")

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "The Excel file is unreadable or corrupted."
    )
    assert session.exec(select(GenerationBatch)).all() == []


def test_create_batch_rejects_workbook_without_tasks(
    session: Session, client: TestClient
) -> None:
    data = _workbook_bytes([[None], ["   "]])

    response = _post(client, data)

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "The Excel file contains no tasks in its first sheet."
    )
    assert session.exec(select(GenerationBatch)).all() == []


def test_create_batch_rejects_unsupported_file_extension(
    session: Session, client: TestClient
) -> None:
    response = _post(client, _workbook_bytes([["Tâche"]]), file_name="lot.xls")

    assert response.status_code == 415
    assert session.exec(select(GenerationBatch)).all() == []


def test_create_batch_rejects_theme_that_is_too_long(
    session: Session, client: TestClient
) -> None:
    data = _workbook_bytes([["Tâche valide"], ["x" * 501]])

    response = _post(client, data)

    assert response.status_code == 400
    assert "exceeds the maximum theme length" in response.json()["detail"]
    assert session.exec(select(GenerationBatch)).all() == []


def test_create_batch_rejects_empty_prompt_template(
    client: TestClient,
) -> None:
    response = _post(
        client, _workbook_bytes([["Tâche"]]), prompt_template="   "
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "The prompt template is empty."}


def test_create_batch_rejects_prompt_template_without_marker(
    session: Session, client: TestClient
) -> None:
    response = _post(
        client,
        _workbook_bytes([["Tâche"]]),
        prompt_template="Rédige un article sur {theme}.",
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": (
            "The prompt template does not contain the marker "
            "XXXXXXXXXXXXXXXXXXXXXXX. Add it where the theme should be "
            "inserted."
        )
    }
    assert session.exec(select(GenerationBatch)).all() == []


def test_create_batch_requires_file_and_prompt_template(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/batches", data={"prompt_template": SKELETON}
    )

    assert response.status_code == 422

    response = client.post(
        "/api/v1/batches",
        files={"file": ("taches.xlsx", _workbook_bytes([["Tâche"]]), XLSX)},
    )

    assert response.status_code == 422
