from typing import Annotated
import json

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, UploadFile, status
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.schemas import (
    CsvCleanReport,
    CsvUploadReport,
    DatasetImportResponse,
    DatasetAnalyticsResponse,
    DatasetListItem,
    DatasetListResponse,
    DatasetRecordsResponse,
    DatasetSummary,
    FeatureEngineeringResponse,
)
from app.database.models import Dataset, DatasetRecord
from app.database.session import get_db
from app.services.authentication import AuthenticatedUser, get_current_user
from app.services.csv_inspection import (
    MAX_UPLOAD_BYTES,
    CsvInspectionError,
    inspect_csv,
)
from app.services.data_cleaning import DataCleaningError, clean_csv
from app.services.dataset_storage import (
    DatasetLimitError,
    DatasetStoreError,
    decode_summary,
    delete_dataset,
    persist_cleaned_dataset,
)
from app.services.feature_engineering import (
    FeatureDatasetNotFound,
    MalformedFeatureDatasetData,
    generate_dataset_analytics,
    generate_dataset_features,
)

router = APIRouter(
    prefix="/datasets",
    tags=["datasets"],
    dependencies=[Depends(get_current_user)],
)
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


@router.post("", response_model=DatasetImportResponse, status_code=status.HTTP_201_CREATED)
async def import_dataset(
    file: UploadFile = File(...),
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetImportResponse:
    try:
        content = await _read_upload(file)
        try:
            return await run_in_threadpool(
                persist_cleaned_dataset,
                db,
                content,
                file.filename or "",
                current.user.id,
            )
        except (CsvInspectionError, DataCleaningError, DatasetLimitError) as error:
            _raise_csv_error(error)
        except DatasetStoreError as error:
            raise HTTPException(
                status_code=500,
                detail={"code": "dataset_storage_error", "message": "The dataset could not be stored."},
            ) from error
    finally:
        await file.close()


@router.get("", response_model=DatasetListResponse)
def list_datasets(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetListResponse:
    try:
        owner_filter = Dataset.owner_user_id == current.user.id
        total = db.scalar(
            select(func.count()).select_from(Dataset).where(owner_filter)
        ) or 0
        datasets = db.scalars(
            select(Dataset)
            .where(owner_filter)
            .order_by(Dataset.created_at.desc(), Dataset.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return DatasetListResponse(
            items=[
                DatasetListItem(
                    id=dataset.id,
                    original_filename=dataset.original_filename,
                    created_at=dataset.created_at,
                    original_rows=dataset.original_rows,
                    cleaned_rows=dataset.cleaned_rows,
                    duplicate_rows_removed=dataset.duplicate_rows_removed,
                    original_columns=dataset.original_columns,
                    cleaned_columns=dataset.cleaned_columns,
                    status=dataset.cleaning_status,
                )
                for dataset in datasets
            ],
            total=total,
            limit=limit,
            offset=offset,
        )
    except SQLAlchemyError as error:
        raise HTTPException(500, detail={"code": "dataset_storage_error", "message": "Datasets could not be retrieved."}) from error


@router.get("/{dataset_id}/records", response_model=DatasetRecordsResponse)
def list_dataset_records(
    dataset_id: Annotated[int, Path(gt=0)],
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetRecordsResponse:
    dataset = db.scalar(
        select(Dataset).where(
            Dataset.id == dataset_id,
            Dataset.owner_user_id == current.user.id,
        )
    )
    if dataset is None:
        raise HTTPException(404, detail={"code": "dataset_not_found", "message": "Dataset not found."})
    total = db.scalar(
        select(func.count()).select_from(DatasetRecord).where(DatasetRecord.dataset_id == dataset_id)
    ) or 0
    records = db.scalars(
        select(DatasetRecord)
        .where(DatasetRecord.dataset_id == dataset_id)
        .order_by(DatasetRecord.source_row_number)
        .limit(limit)
        .offset(offset)
    ).all()
    return DatasetRecordsResponse(
        dataset_id=dataset_id,
        total=total,
        limit=limit,
        offset=offset,
        records=[
            {"source_row_number": record.source_row_number, "data": json.loads(record.cleaned_data_json)}
            for record in records
        ],
    )


@router.get("/{dataset_id}/features", response_model=FeatureEngineeringResponse)
def get_dataset_features(
    dataset_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FeatureEngineeringResponse:
    try:
        return FeatureEngineeringResponse.model_validate(
            generate_dataset_features(db, dataset_id, owner_user_id=current.user.id)
        )
    except FeatureDatasetNotFound as error:
        raise HTTPException(
            404,
            detail={"code": "dataset_not_found", "message": "Dataset not found."},
        ) from error
    except MalformedFeatureDatasetData as error:
        raise HTTPException(
            500,
            detail={"code": "dataset_data_error", "message": "Stored dataset data could not be processed."},
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            500,
            detail={"code": "dataset_storage_error", "message": "Feature data could not be retrieved."},
        ) from error


@router.get("/{dataset_id}/analytics", response_model=DatasetAnalyticsResponse)
def get_dataset_analytics(
    dataset_id: Annotated[int, Path(gt=0)],
    limit: int = Query(default=10, ge=1, le=25),
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetAnalyticsResponse:
    try:
        return DatasetAnalyticsResponse.model_validate(
            generate_dataset_analytics(db, dataset_id, limit, owner_user_id=current.user.id)
        )
    except FeatureDatasetNotFound as error:
        raise HTTPException(
            404,
            detail={"code": "dataset_not_found", "message": "Dataset not found."},
        ) from error
    except MalformedFeatureDatasetData as error:
        raise HTTPException(
            500,
            detail={"code": "dataset_data_error", "message": "Stored dataset data could not be processed."},
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            500,
            detail={"code": "dataset_storage_error", "message": "Dataset analytics could not be retrieved."},
        ) from error


@router.get("/{dataset_id}", response_model=DatasetSummary)
def get_dataset(
    dataset_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetSummary:
    dataset = db.scalar(
        select(Dataset).where(
            Dataset.id == dataset_id,
            Dataset.owner_user_id == current.user.id,
        )
    )
    if dataset is None:
        raise HTTPException(404, detail={"code": "dataset_not_found", "message": "Dataset not found."})
    return DatasetSummary.model_validate(decode_summary(dataset))


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_dataset(
    dataset_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    try:
        if not delete_dataset(db, dataset_id, current.user.id):
            raise HTTPException(404, detail={"code": "dataset_not_found", "message": "Dataset not found."})
    except DatasetStoreError as error:
        raise HTTPException(500, detail={"code": "dataset_storage_error", "message": "The dataset could not be deleted."}) from error
