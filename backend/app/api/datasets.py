from fastapi import APIRouter, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.schemas import CsvUploadReport
from app.services.csv_inspection import (
    MAX_UPLOAD_BYTES,
    CsvInspectionError,
    inspect_csv,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])
READ_CHUNK_BYTES = 64 * 1024


@router.post("/upload", response_model=CsvUploadReport)
async def upload_dataset(file: UploadFile = File(...)) -> CsvUploadReport:
    chunks: list[bytes] = []
    total_bytes = 0
    try:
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

        try:
            return await run_in_threadpool(inspect_csv, b"".join(chunks), file.filename or "")
        except CsvInspectionError as error:
            raise HTTPException(
                status_code=error.status_code,
                detail={"code": error.code, "message": error.message},
            ) from error
    finally:
        await file.close()
