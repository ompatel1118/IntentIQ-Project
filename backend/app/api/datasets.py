from fastapi import APIRouter, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.schemas import CsvCleanReport, CsvUploadReport
from app.services.csv_inspection import (
    MAX_UPLOAD_BYTES,
    CsvInspectionError,
    inspect_csv,
)
from app.services.data_cleaning import DataCleaningError, clean_csv

router = APIRouter(prefix="/datasets", tags=["datasets"])
READ_CHUNK_BYTES = 64 * 1024


async def _read_upload(file: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total_bytes = 0
    while chunk := await file.read(READ_CHUNK_BYTES):
        total_bytes += len(chunk)
        if total_bytes > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "file_too_large",
                    "message": "CSV uploads must not exceed 10 MiB.",
                },
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _raise_csv_error(error: CsvInspectionError | DataCleaningError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    ) from error


@router.post("/upload", response_model=CsvUploadReport)
async def upload_dataset(file: UploadFile = File(...)) -> CsvUploadReport:
    try:
        content = await _read_upload(file)
        try:
            return await run_in_threadpool(inspect_csv, content, file.filename or "")
        except CsvInspectionError as error:
            _raise_csv_error(error)
    finally:
        await file.close()


@router.post("/clean", response_model=CsvCleanReport)
async def clean_dataset(file: UploadFile = File(...)) -> CsvCleanReport:
    try:
        content = await _read_upload(file)
        try:
            return await run_in_threadpool(clean_csv, content, file.filename or "")
        except (CsvInspectionError, DataCleaningError) as error:
            _raise_csv_error(error)
    finally:
        await file.close()
