from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.schemas import ModelTrainRequest, PredictionBatchResponse, TrainedModelRead
from app.database.models import TrainedModel
from app.database.session import get_db
from app.ml.pipeline import (
    MLValidationError,
    delete_trained_model,
    predict_accounts,
    predict_dataset,
    serialize_trained_model,
    train_intent_model,
)
from app.services.authentication import AuthenticatedUser, get_current_user

router = APIRouter(
    prefix="/ml",
    tags=["machine-learning"],
    dependencies=[Depends(get_current_user)],
)


def _raise_ml_error(error: MLValidationError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    ) from error


@router.get("/models", response_model=list[TrainedModelRead])
def list_models(
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    models = db.scalars(
        select(TrainedModel)
        .where(TrainedModel.owner_user_id == current.user.id)
        .order_by(TrainedModel.created_at.desc(), TrainedModel.id.desc())
    ).all()
    return [serialize_trained_model(m) for m in models]


@router.post("/train", response_model=TrainedModelRead, status_code=status.HTTP_201_CREATED)
async def train_model(
    payload: ModelTrainRequest,
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return await run_in_threadpool(
            train_intent_model,
            db,
            dataset_id=payload.dataset_id,
            owner_user_id=current.user.id,
            target_column=payload.target_column,
            algorithm=payload.algorithm,
            name=payload.name,
        )
    except MLValidationError as error:
        _raise_ml_error(error)


@router.post("/models/{model_id}/predict/dataset/{dataset_id}", response_model=PredictionBatchResponse)
async def score_dataset(
    model_id: Annotated[int, Path(gt=0)],
    dataset_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return await run_in_threadpool(
            predict_dataset,
            db,
            model_id=model_id,
            dataset_id=dataset_id,
            owner_user_id=current.user.id,
        )
    except MLValidationError as error:
        _raise_ml_error(error)


@router.post("/models/{model_id}/predict/accounts", response_model=PredictionBatchResponse)
async def score_accounts(
    model_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return await run_in_threadpool(
            predict_accounts,
            db,
            model_id=model_id,
            owner_user_id=current.user.id,
        )
    except MLValidationError as error:
        _raise_ml_error(error)


@router.delete("/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_model(
    model_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if not delete_trained_model(db, model_id, current.user.id):
        raise HTTPException(
            status_code=404,
            detail={"code": "model_not_found", "message": "Trained model not found."},
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
