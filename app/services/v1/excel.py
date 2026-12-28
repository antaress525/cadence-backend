"""Extract task themes from an uploaded Excel workbook."""

from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.models import THEME_MAX_LENGTH

SUPPORTED_SUFFIXES = (".xlsx", ".xlsm")


class WorkbookError(ValueError):
    """The uploaded workbook cannot be turned into tasks."""


def extract_themes(data: bytes) -> list[str]:
    """Return the non-empty values of the first column of the first sheet.

    The workbook has no header row: every non-empty cell in the first column
    is a task, in worksheet order. Blank rows and other columns are ignored.
    """
    if not data:
        raise WorkbookError("The Excel file is empty.")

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
            "The Excel file is unreadable or corrupted."
        ) from exc

    try:
        if not workbook.worksheets:
            raise WorkbookError("The Excel file contains no sheets.")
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
                    "Task on row "
                    f"{row_number} exceeds the maximum theme length."
                )
            themes.append(theme)
    finally:
        workbook.close()

    if not themes:
        raise WorkbookError(
            "The Excel file contains no tasks in its first sheet."
        )
    return themes
