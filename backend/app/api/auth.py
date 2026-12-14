from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.schemas import AuthLoginRequest, AuthRegisterRequest, AuthSessionResponse, AuthUserRead
from app.database.models import User
from app.database.session import get_db
from app.services.auth_rate_limiter import (
    RateLimit,
    RateLimitExceeded,
    consume_rate_limits,
    reset_login_failures,
    resolve_client_ip,
)
from app.services.authentication import (
    AuthenticatedUser,
    create_session,
    get_current_user,
    hash_password,
    session_response,
    verify_password,
    verify_unknown_user_password,
)

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/register", response_model=AuthSessionResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: AuthRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    _enforce_rate_limits(
        db,
        (
            RateLimit("register_ip_hour", resolve_client_ip(request), 5, 60 * 60),
            RateLimit("register_email_day", payload.email, 3, 24 * 60 * 60),
        ),
    )
    user = User(
        email=payload.email,
        display_name=payload.display_name,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.flush()
        raw_token, auth_session = create_session(db, user)
        db.commit()
        db.refresh(user)
        db.refresh(auth_session)
        return session_response(raw_token, auth_session, user)
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "email_already_registered", "message": "An account with this email already exists."},
        ) from error
    except SQLAlchemyError as error:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={"code": "authentication_storage_error", "message": "The account could not be created."},
        ) from error


@router.post("/login", response_model=AuthSessionResponse)
def login(payload: AuthLoginRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    _enforce_rate_limits(
        db,
        (
            RateLimit("login_email", payload.email, 5, 15 * 60),
            RateLimit("login_ip", resolve_client_ip(request), 30, 15 * 60),
        ),
    )
    try:
        user = db.scalar(select(User).where(User.email == payload.email))
        encoded_hash = user.password_hash if user is not None else ""
        password_matches = verify_password(payload.password, encoded_hash) if encoded_hash else False
        if user is None:
            # Perform the same memory-hard verification for unknown emails to reduce enumeration timing.
            verify_unknown_user_password(payload.password)
        if user is None or not password_matches:
            raise HTTPException(
                status_code=401,
                detail={"code": "invalid_credentials", "message": "Email or password is incorrect."},
                headers={"WWW-Authenticate": "Bearer"},
            )

        reset_login_failures(db, payload.email)
        raw_token, auth_session = create_session(db, user)
        db.commit()
        db.refresh(auth_session)
        return session_response(raw_token, auth_session, user)
    except HTTPException:
        raise
    except SQLAlchemyError as error:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={"code": "authentication_storage_error", "message": "The session could not be created."},
        ) from error


def _enforce_rate_limits(db: Session, limits: tuple[RateLimit, ...]) -> None:
    try:
        consume_rate_limits(db, limits)
    except RateLimitExceeded as error:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "authentication_rate_limited",
                "message": "Too many authentication attempts. Try again later.",
            },
            headers={"Retry-After": str(error.retry_after)},
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "authentication_temporarily_unavailable",
                "message": "Authentication is temporarily unavailable. Try again later.",
            },
            headers={"Retry-After": "5"},
        ) from error


@router.get("/me", response_model=AuthUserRead)
def get_me(current: AuthenticatedUser = Depends(get_current_user)) -> User:
    return current.user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    current: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    current.session.revoked_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={"code": "authentication_storage_error", "message": "The session could not be closed."},
        ) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
