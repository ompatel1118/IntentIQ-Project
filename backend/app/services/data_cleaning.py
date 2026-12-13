import json
import re
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from app.services.csv_inspection import open_csv

_SEPARATORS = re.compile(r"[\s-]+")
_REPEATED_UNDERSCORES = re.compile(r"_+")
_INTEGER = re.compile(r"^[+-]?\d+$")
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
MAX_EMPLOYEE_COUNT = 2**63 - 1
_MAX_EMPLOYEE_COUNT_TEXT = str(MAX_EMPLOYEE_COUNT)
_MISSING_MARKERS = {"", "null", "none", "n/a", "nan"}
_MAX_EXAMPLES_PER_COLUMN = 5
_MAX_EXAMPLE_VALUE_CHARS = 160
MAX_IMPORT_ROWS = 50_000


class DataCleaningError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def normalize_column_name(name: str) -> str:
    """Normalize a header while preserving meaningful punctuation and underscores."""
    normalized = name.strip().lower()
    normalized = _SEPARATORS.sub("_", normalized)
    return _REPEATED_UNDERSCORES.sub("_", normalized)


def _missing_or_trimmed(value: str) -> str | None:
    trimmed = value.strip()
    if trimmed.casefold() in _MISSING_MARKERS:
        return None
    return trimmed


def _clean_value(column: str, value: str) -> tuple[Any, str | None]:
    cleaned = _missing_or_trimmed(value)
    if column == "company_name":
        if cleaned is None:
            return None, "company name cannot be empty"
        return cleaned, None

    if cleaned is None:
        return None, None

    if column == "employee_count":
        if not _INTEGER.fullmatch(cleaned):
            return cleaned, "must be a whole number"

        digits = cleaned.lstrip("+-").lstrip("0") or "0"
        if cleaned.startswith("-") and digits != "0":
            return cleaned, "must be nonnegative"
        if len(digits) > len(_MAX_EMPLOYEE_COUNT_TEXT) or (
            len(digits) == len(_MAX_EMPLOYEE_COUNT_TEXT) and digits > _MAX_EMPLOYEE_COUNT_TEXT
        ):
            return cleaned, f"must not exceed {MAX_EMPLOYEE_COUNT} (SQLite integer range)"
        return int(digits), None

    if column == "annual_revenue":
        if not _NUMBER.fullmatch(cleaned):
            return cleaned, "must be a nonnegative numeric value"
        try:
            amount = Decimal(cleaned)
        except InvalidOperation:
            return cleaned, "must be a nonnegative numeric value"
        if not amount.is_finite() or amount < 0:
            return cleaned, "must be a nonnegative numeric value"
        # Keep the validated source text to preserve precision and avoid exponent expansion.
        return cleaned, None

    # Website values are deliberately only trimmed; other text is preserved after trim.
    return cleaned, None


def _example_value(value: Any) -> str | None:
    if value is None:
        return None
    rendered = str(value)
    if len(rendered) > _MAX_EXAMPLE_VALUE_CHARS:
        return rendered[:_MAX_EXAMPLE_VALUE_CHARS] + "…"
    return rendered


def clean_csv(
    content: bytes,
    filename: str,
    row_consumer: Callable[[int, dict[str, Any]], None] | None = None,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Stream and clean a validated CSV, returning bounded report data only."""
    with open_csv(content, filename) as (original_headers, csv_rows):
        normalized_headers = [normalize_column_name(name) for name in original_headers]
        if any(not name for name in normalized_headers):
            raise DataCleaningError(422, "empty_normalized_column", "Column names must not be empty after normalization.")

        normalized_set = set(normalized_headers)
        if len(normalized_set) != len(normalized_headers):
            raise DataCleaningError(422, "normalized_column_collision", "Multiple CSV columns map to the same normalized name.")

        column_mapping = dict(zip(original_headers, normalized_headers))
        missing_values = {name: 0 for name in normalized_headers}
        invalid_values = {name: 0 for name in normalized_headers}
        invalid_examples: dict[str, list[dict[str, Any]]] = {name: [] for name in normalized_headers}
        preview: list[dict[str, Any]] = []
        original_rows = 0
        cleaned_rows = 0
        duplicate_rows_removed = 0

        with closing(sqlite3.connect("")) as duplicate_db:
            duplicate_db.execute(
                "CREATE TABLE seen_rows (row_value BLOB PRIMARY KEY) WITHOUT ROWID"
            )
            for row in csv_rows:
                original_rows += 1
                if max_rows is not None and original_rows > max_rows:
                    raise DataCleaningError(
                        413,
                        "dataset_row_limit_exceeded",
                        f"CSV imports cannot exceed {max_rows:,} data rows.",
                    )
                cleaned_row: list[Any] = []
                row_issues: list[tuple[int, Any, str]] = []
                for index, (column, value) in enumerate(zip(normalized_headers, row)):
                    cleaned_value, issue = _clean_value(column, value)
                    cleaned_row.append(cleaned_value)
                    if issue:
                        row_issues.append((index, cleaned_value, issue))

                serialized = json.dumps(cleaned_row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                cursor = duplicate_db.execute(
                    "INSERT OR IGNORE INTO seen_rows (row_value) VALUES (?)",
                    (serialized,),
                )
                if cursor.rowcount == 0:
                    duplicate_rows_removed += 1
                    continue

                cleaned_rows += 1
                cleaned_record = dict(zip(normalized_headers, cleaned_row))
                if row_consumer is not None:
                    row_consumer(original_rows, cleaned_record)
                if len(preview) < 5:
                    preview.append(cleaned_record)

                for index, value in enumerate(cleaned_row):
                    if value is None:
                        missing_values[normalized_headers[index]] += 1
                for index, value, reason in row_issues:
                    column = normalized_headers[index]
                    invalid_values[column] += 1
                    if len(invalid_examples[column]) < _MAX_EXAMPLES_PER_COLUMN:
                        invalid_examples[column].append({
                            "row_number": original_rows,
                            "value": _example_value(value),
                            "reason": reason,
                        })

    if original_rows == 0:
        raise DataCleaningError(400, "no_data_rows", "The CSV must contain at least one data row.")

    has_invalid_values = any(invalid_values.values())
    return {
        "original_rows": original_rows,
        "cleaned_rows": cleaned_rows,
        "original_columns": len(original_headers),
        "cleaned_columns": len(normalized_headers),
        "duplicate_rows_removed": duplicate_rows_removed,
        "missing_values": missing_values,
        "invalid_values": invalid_values,
        "invalid_examples": {name: examples for name, examples in invalid_examples.items() if examples},
        "column_mapping": column_mapping,
        "status": "completed_with_errors" if has_invalid_values else "completed",
        "preview": preview,
    }
