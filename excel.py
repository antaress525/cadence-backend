"""Extract task themes from an uploaded Excel workbook."""

from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from models import THEME_MAX_LENGTH

SUPPORTED_SUFFIXES = (".xlsx", ".xlsm")


class WorkbookError(ValueError):
    """The uploaded workbook cannot be turned into tasks."""


def extract_themes(data: bytes) -> list[str]:
    """Return the non-empty values of the first column of the first sheet.

    The workbook has no header row: every non-empty cell in the first column
    is a task, in worksheet order. Blank rows and other columns are ignored.
    """
    if not data:
        raise WorkbookError("Le fichier Excel est vide.")

    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (
        BadZipFile,
        InvalidFileException,
        KeyError,
        OSError,
        ParseError,
        TypeError,
        ValueError,
    ) as exc:
        raise WorkbookError(
            "Le fichier Excel est illisible ou corrompu."
        ) from exc

    try:
        if not workbook.worksheets:
            raise WorkbookError("Le fichier Excel ne contient aucune feuille.")
        worksheet = workbook.worksheets[0]
        themes: list[str] = []
        rows = worksheet.iter_rows(min_col=1, max_col=1, values_only=True)
        for row_number, row in enumerate(rows, start=1):
            value = row[0]
            if value is None:
                continue
            theme = str(value).strip()
            if not theme:
                continue
            if len(theme) > THEME_MAX_LENGTH:
                raise WorkbookError(
                    "La tâche ligne "
                    f"{row_number} dépasse la longueur maximale du thème."
                )
            themes.append(theme)
    finally:
        workbook.close()

    if not themes:
        raise WorkbookError(
            "Le fichier Excel ne contient aucune tâche "
            "dans sa première feuille."
        )
    return themes
