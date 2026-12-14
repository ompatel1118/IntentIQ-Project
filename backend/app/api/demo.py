from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.schemas import DemoSeedResponse
from app.database.session import get_db
from app.services.authentication import AuthenticatedUser, get_current_user
from app.services.dataset_storage import DatasetLimitError, DatasetStoreError
from app.services.demo_seed import seed_demo_workspace

router = APIRouter(
    prefix="/demo",
    tags=["demo"],
    dependencies=[Depends(get_current_user)],
)


@router.post("/seed", response_model=DemoSeedResponse)
async def seed_demo(
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return await run_in_threadpool(seed_demo_workspace, db, current.user.id)
    except DatasetLimitError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        ) from error
    except DatasetStoreError as error:
        raise HTTPException(
            status_code=500,
            detail={"code": "demo_seed_error", "message": "Demo data could not be loaded."},
        ) from error
