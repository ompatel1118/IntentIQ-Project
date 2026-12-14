import json
import re
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.models import Dataset, DatasetRecord
from app.services.csv_inspection import CsvInspectionError
from app.services.data_cleaning import MAX_IMPORT_ROWS, DataCleaningError, clean_csv

MAX_STORED_DATASETS = 20
INSERT_BATCH_SIZE = 500
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class DatasetStoreError(Exception):
    """An internal storage failure with no database details for clients."""


class DatasetLimitError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def sanitize_filename(filename: str) -> str:
    portable = filename.replace("\\", "/")
    name = PurePosixPath(portable).name
    name = _CONTROL_CHARS.sub("", name).strip()
    if not name or name in {".", ".."}:
        name = "upload.csv"
    return name[:255]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def persist_cleaned_dataset(
    db: Session,
    content: bytes,
    filename: str,
    owner_user_id: int,
) -> dict[str, Any]:
    """Persist a completely cleaned dataset atomically, retaining only bounded batches in memory."""
    try:
        # Serialize dataset-count checks with imports across SQLite connections.
        db.execute(text("BEGIN IMMEDIATE"))
        dataset_count = db.scalar(
            select(func.count()).select_from(Dataset).where(Dataset.owner_user_id == owner_user_id)
        ) or 0
        if dataset_count >= MAX_STORED_DATASETS:
            raise DatasetLimitError(
                409,
                "dataset_limit_reached",
                "The maximum of 20 stored datasets has been reached. Delete an existing dataset before importing another.",
            )

        dataset = Dataset(
            owner_user_id=owner_user_id,
            original_filename=sanitize_filename(filename),
            original_rows=0,
            cleaned_rows=0,
            duplicate_rows_removed=0,
            original_columns=0,
            cleaned_columns=0,
            column_mapping_json="{}",
            missing_values_json="{}",
            invalid_values_json="{}",
            cleaning_status="completed",
        )
        db.add(dataset)
        db.flush()

        batch: list[dict[str, Any]] = []

        def consume(source_row_number: int, cleaned_record: dict[str, Any]) -> None:
            batch.append({
                "dataset_id": dataset.id,
                "source_row_number": source_row_number,
                "cleaned_data_json": _json(cleaned_record),
            })
            if len(batch) >= INSERT_BATCH_SIZE:
                db.execute(insert(DatasetRecord), batch)
                batch.clear()

        report = clean_csv(content, filename, row_consumer=consume, max_rows=MAX_IMPORT_ROWS)
        if batch:
            db.execute(insert(DatasetRecord), batch)

        dataset.original_rows = report["original_rows"]
        dataset.cleaned_rows = report["cleaned_rows"]
        dataset.duplicate_rows_removed = report["duplicate_rows_removed"]
        dataset.original_columns = report["original_columns"]
        dataset.cleaned_columns = report["cleaned_columns"]
        dataset.column_mapping_json = _json(report["column_mapping"])
        dataset.missing_values_json = _json(report["missing_values"])
        dataset.invalid_values_json = _json(report["invalid_values"])
        dataset.cleaning_status = report["status"]
        db.commit()

        return {
            "id": dataset.id,
            "original_filename": dataset.original_filename,
            "created_at": dataset.created_at,
            "original_rows": dataset.original_rows,
            "cleaned_rows": dataset.cleaned_rows,
            "duplicate_rows_removed": dataset.duplicate_rows_removed,
            "original_columns": dataset.original_columns,
            "cleaned_columns": dataset.cleaned_columns,
            "column_mapping": report["column_mapping"],
            "missing_values": report["missing_values"],
            "invalid_values": report["invalid_values"],
            "invalid_examples": report["invalid_examples"],
            "status": report["status"],
            "preview": report["preview"],
        }
    except (DataCleaningError, CsvInspectionError, DatasetLimitError):
        db.rollback()
        raise
    except SQLAlchemyError as error:
        db.rollback()
        raise DatasetStoreError from error
    except Exception as error:
        db.rollback()
        raise DatasetStoreError from error


def decode_summary(dataset: Dataset) -> dict[str, Any]:
    return {
        "id": dataset.id,
        "original_filename": dataset.original_filename,
        "created_at": dataset.created_at,
        "original_rows": dataset.original_rows,
        "cleaned_rows": dataset.cleaned_rows,
        "duplicate_rows_removed": dataset.duplicate_rows_removed,
        "original_columns": dataset.original_columns,
        "cleaned_columns": dataset.cleaned_columns,
        "column_mapping": json.loads(dataset.column_mapping_json),
        "missing_values": json.loads(dataset.missing_values_json),
        "invalid_values": json.loads(dataset.invalid_values_json),
        "status": dataset.cleaning_status,
    }


def delete_dataset(db: Session, dataset_id: int, owner_user_id: int) -> bool:
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        dataset = db.scalar(
            select(Dataset).where(
                Dataset.id == dataset_id,
                Dataset.owner_user_id == owner_user_id,
            )
        )
        if dataset is None:
            db.rollback()
            return False
        db.execute(delete(DatasetRecord).where(DatasetRecord.dataset_id == dataset_id))
        db.delete(dataset)
        db.commit()
        return True
    except SQLAlchemyError as error:
        db.rollback()
        raise DatasetStoreError from error
