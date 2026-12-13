import csv
import hashlib
import io
import json
import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Iterator

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_COLUMNS = 2000
MAX_FIELD_CHARS = 128 * 1024
_CSV_PARSE_LOCK = threading.Lock()

_INTEGER = re.compile(r"^[+-]?\d+$")
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


class CsvInspectionError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _error(status_code: int, code: str, message: str) -> CsvInspectionError:
    return CsvInspectionError(status_code, code, message)


def _detected_type(value: str) -> str:
    normalized = value.strip().casefold()
    if normalized in {"true", "false"}:
        return "boolean"
    if _INTEGER.fullmatch(normalized):
        return "integer"
    if _NUMBER.fullmatch(normalized):
        return "number"
    return "string"


def _merge_type(current: str | None, detected: str) -> str:
    if current is None or current == detected:
        return detected
    if {current, detected} <= {"integer", "number"}:
        return "number"
    return "string"


def _guard_header_columns(text: str) -> None:
    """Count header columns without materializing a potentially huge header row."""
    columns = 1
    in_quotes = False
    at_field_start = True
    index = 0

    while index < len(text):
        char = text[index]
        if in_quotes:
            if char == '"':
                if index + 1 < len(text) and text[index + 1] == '"':
                    index += 2
                    continue
                in_quotes = False
        elif char == '"' and at_field_start:
            in_quotes = True
            at_field_start = False
        elif char == ",":
            columns += 1
            if columns > MAX_COLUMNS:
                raise _error(422, "too_many_columns", f"CSV files may contain at most {MAX_COLUMNS} columns.")
            at_field_start = True
        elif char in "\r\n":
            if columns == 1 and at_field_start:
                # Ignore leading blank records, matching the CSV reader below.
                if char == "\r" and index + 1 < len(text) and text[index + 1] == "\n":
                    index += 1
                index += 1
                continue
            return
        else:
            at_field_start = False
        index += 1


@contextmanager
def open_csv(content: bytes, filename: str) -> Iterator[tuple[list[str], Iterator[list[str]]]]:
    """Validate CSV headers and expose a bounded row iterator."""
    if Path(filename).suffix.casefold() != ".csv":
        raise _error(415, "unsupported_file_type", "Upload a file with a .csv extension.")
    if not content or not content.strip():
        raise _error(400, "empty_file", "The uploaded CSV file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise _error(413, "file_too_large", "CSV uploads must not exceed 10 MiB.")

    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise _error(400, "invalid_encoding", "CSV files must use UTF-8 encoding.") from error
    if not decoded.strip():
        raise _error(400, "empty_file", "The uploaded CSV file is empty.")
    if "\x00" in decoded:
        raise _error(400, "malformed_csv", "The uploaded content is not a valid CSV file.")

    _guard_header_columns(decoded)

    # csv.field_size_limit is process-global. Serialize CSV parsing and restore
    # the previous value so concurrent upload requests cannot race this setting.
    with _CSV_PARSE_LOCK:
        previous_field_limit = csv.field_size_limit()
        try:
            csv.field_size_limit(MAX_FIELD_CHARS)
            reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
            header = next((row for row in reader if row), None)
            if header is None or not any(name.strip() for name in header):
                raise _error(400, "missing_headers", "The CSV must contain a non-empty header row.")
            if any(not name.strip() for name in header):
                raise _error(400, "missing_headers", "Every CSV column must have a header name.")

            normalized_headers = [name.strip().casefold() for name in header]
            if len(normalized_headers) != len(set(normalized_headers)):
                raise _error(400, "duplicate_headers", "CSV column names must be unique, ignoring case and surrounding spaces.")

            def validated_rows() -> Iterator[list[str]]:
                try:
                    for row in reader:
                        if not row:
                            continue
                        if len(row) != len(header):
                            raise _error(400, "malformed_csv", "Every data row must match the number of header columns.")
                        yield row
                except csv.Error as error:
                    raise _csv_error(error) from error

            yield header, validated_rows()
        except csv.Error as error:
            raise _csv_error(error) from error
        finally:
            csv.field_size_limit(previous_field_limit)


def _csv_error(error: csv.Error) -> CsvInspectionError:
    if "field larger than field limit" in str(error):
        return _error(400, "field_too_large", f"CSV fields may not exceed {MAX_FIELD_CHARS} characters.")
    return _error(400, "malformed_csv", "The uploaded content is not a valid CSV file.")


def inspect_csv(content: bytes, filename: str) -> dict[str, Any]:
    """Validate and summarize a bounded UTF-8 CSV without persisting the upload."""
    with open_csv(content, filename) as (header, rows_iterator):
        rows = 0
        duplicate_rows = 0
        preview: list[dict[str, str | None]] = []
        missing_values = {name: 0 for name in header}
        inferred_types: list[str | None] = [None] * len(header)

        with closing(sqlite3.connect("")) as duplicate_db:
            duplicate_db.execute(
                "CREATE TABLE seen_rows (row_hash BLOB NOT NULL, row_value BLOB NOT NULL, "
                "PRIMARY KEY (row_hash, row_value)) WITHOUT ROWID"
            )
            for row in rows_iterator:
                rows += 1
                for index, value in enumerate(row):
                    if not value.strip():
                        missing_values[header[index]] += 1
                    else:
                        inferred = _detected_type(value)
                        inferred_types[index] = _merge_type(inferred_types[index], inferred)

                if len(preview) < 5:
                    preview.append({
                        name: value if value.strip() else None
                        for name, value in zip(header, row)
                    })

                row_value = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                row_hash = hashlib.sha256(row_value).digest()
                cursor = duplicate_db.execute(
                    "INSERT OR IGNORE INTO seen_rows (row_hash, row_value) VALUES (?, ?)",
                    (row_hash, row_value),
                )
                if cursor.rowcount == 0:
                    duplicate_rows += 1

    if rows == 0:
        raise _error(400, "no_data_rows", "The CSV must contain at least one data row.")

    return {
        "original_filename": filename,
        "rows": rows,
        "columns": len(header),
        "column_names": header,
        "column_types": {
            name: inferred_types[index] or "empty"
            for index, name in enumerate(header)
        },
        "preview": preview,
        "missing_values": missing_values,
        "duplicate_rows": duplicate_rows,
    }
