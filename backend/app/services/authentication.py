from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import os
import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.models import AuthSession, User
from app.database.session import SessionLocal, get_db

SESSION_TTL_HOURS = 12
_password_hash = PasswordHash.recommended()
_dummy_password_hash = _password_hash.hash(secrets.token_urlsafe(32))
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    user: User
    session: AuthSession


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        return _password_hash.verify(password, encoded_hash)
    except PwdlibError:
        # A corrupt or unsupported stored hash must fail closed like a bad password.
        return False


def verify_unknown_user_password(password: str) -> None:
    """Perform a comparable password hash verification without an account match."""
    verify_password(password, _dummy_password_hash)


def create_session(db: Session, user: User) -> tuple[str, AuthSession]:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=SESSION_TTL_HOURS)
    db.execute(
        delete(AuthSession).where(
            (AuthSession.expires_at <= now) | (AuthSession.revoked_at.is_not(None))
        )
    )
    auth_session = AuthSession(
        user_id=user.id,
        token_hash=hashlib.sha256(raw_token.encode("ascii")).hexdigest(),
        expires_at=expires_at,
    )
    db.add(auth_session)
    return raw_token, auth_session


def session_response(raw_token: str, auth_session: AuthSession, user: User) -> dict:
    expires_at = auth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "created_at": user.created_at,
        },
    }


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "authentication_required", "message": "A valid session is required."},
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise _unauthorized()

    try:
        token_bytes = credentials.credentials.encode("ascii")
    except UnicodeEncodeError:
        raise _unauthorized() from None
    token_hash = hashlib.sha256(token_bytes).hexdigest()
    result = db.execute(
        select(AuthSession, User)
        .join(User, User.id == AuthSession.user_id)
        .where(AuthSession.token_hash == token_hash)
    ).first()
    if result is None:
        raise _unauthorized()

    auth_session, user = result
    if auth_session.revoked_at is not None:
        raise _unauthorized()
    expires_at = auth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        auth_session.revoked_at = datetime.now(timezone.utc)
        db.commit()
        raise _unauthorized()
    return AuthenticatedUser(user=user, session=auth_session)


def bootstrap_legacy_owner() -> None:
    """Optionally assign pre-authentication rows to an explicitly configured owner."""
    raw_email = os.getenv("INTENTIQ_BOOTSTRAP_EMAIL", "")
    password = os.getenv("INTENTIQ_BOOTSTRAP_PASSWORD", "")
    if not raw_email and not password:
        return
    if not password or len(password) < 12 or len(password) > 128:
        raise RuntimeError(
            "Legacy data bootstrap requires INTENTIQ_BOOTSTRAP_EMAIL and a 12–128 character INTENTIQ_BOOTSTRAP_PASSWORD."
        )

    from app.api.schemas import _normalize_email

    try:
        email = _normalize_email(raw_email)
    except ValueError as error:
        raise RuntimeError("INTENTIQ_BOOTSTRAP_EMAIL must be a valid email address.") from error

    from app.database.models import Account, Dataset

    db = SessionLocal()
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                display_name="Legacy data owner",
                password_hash=hash_password(password),
            )
            db.add(user)
            db.flush()
        db.query(Account).filter(Account.owner_user_id.is_(None)).update(
            {Account.owner_user_id: user.id}, synchronize_session=False
        )
        db.query(Dataset).filter(Dataset.owner_user_id.is_(None)).update(
            {Dataset.owner_user_id: user.id}, synchronize_session=False
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
