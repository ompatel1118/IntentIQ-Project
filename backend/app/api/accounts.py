from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import AccountCreate, AccountRead, AccountUpdate
from app.database.models import Account
from app.database.session import get_db
from app.services.authentication import AuthenticatedUser, get_current_user

router = APIRouter(
    prefix="/accounts",
    tags=["accounts"],
    dependencies=[Depends(get_current_user)],
)


def _get_account_or_404(account_id: int, db: Session, owner_user_id: int) -> Account:
    account = db.scalar(
        select(Account).where(
            Account.id == account_id,
            Account.owner_user_id == owner_user_id,
        )
    )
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
def create_account(
    payload: AccountCreate,
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Account:
    account = Account(**payload.model_dump(), owner_user_id=current.user.id)
    db.add(account)
    return _commit_account(db, account)


@router.get("", response_model=list[AccountRead])
def list_accounts(
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Account]:
    return list(db.scalars(
        select(Account)
        .where(Account.owner_user_id == current.user.id)
        .order_by(Account.id)
    ).all())


@router.get("/{account_id}", response_model=AccountRead)
def get_account(
    account_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Account:
    return _get_account_or_404(account_id, db, current.user.id)


@router.put("/{account_id}", response_model=AccountRead)
def update_account(
    payload: AccountUpdate,
    account_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Account:
    account = _get_account_or_404(account_id, db, current.user.id)
    for field, value in payload.model_dump().items():
        setattr(account, field, value)
    return _commit_account(db, account)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    account_id: Annotated[int, Path(gt=0)],
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    account = _get_account_or_404(account_id, db, current.user.id)
    db.delete(account)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
