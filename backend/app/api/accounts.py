from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import AccountCreate, AccountRead, AccountUpdate
from app.database.models import Account
from app.database.session import get_db

router = APIRouter(prefix="/accounts", tags=["accounts"])


def _get_account_or_404(account_id: int, db: Session) -> Account:
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "account_not_found", "message": "Account not found."},
        )
    return account


def _commit_account(db: Session, account: Account) -> Account:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "account_conflict",
                "message": "An account with this website/domain already exists.",
            },
        ) from error

    db.refresh(account)
    return account


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, db: Session = Depends(get_db)) -> Account:
    account = Account(**payload.model_dump())
    db.add(account)
    return _commit_account(db, account)


@router.get("", response_model=list[AccountRead])
def list_accounts(db: Session = Depends(get_db)) -> list[Account]:
    return list(db.scalars(select(Account).order_by(Account.id)).all())


@router.get("/{account_id}", response_model=AccountRead)
def get_account(
    account_id: Annotated[int, Path(gt=0)],
    db: Session = Depends(get_db),
) -> Account:
    return _get_account_or_404(account_id, db)


@router.put("/{account_id}", response_model=AccountRead)
def update_account(
    payload: AccountUpdate,
    account_id: Annotated[int, Path(gt=0)],
    db: Session = Depends(get_db),
) -> Account:
    account = _get_account_or_404(account_id, db)
    for field, value in payload.model_dump().items():
        setattr(account, field, value)
    return _commit_account(db, account)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    account_id: Annotated[int, Path(gt=0)],
    db: Session = Depends(get_db),
) -> Response:
    account = _get_account_or_404(account_id, db)
    db.delete(account)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
