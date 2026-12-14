"""SQLite-backed authentication throttling with HMACed identifiers."""

from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
import math
import time

from fastapi import Request
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.config import get_rate_limit_hmac_key, get_trusted_proxy_networks
from app.database.models import AuthRateLimitBucket

DAY_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class RateLimit:
    scope: str
    identifier: str
    maximum: int
    window_seconds: int


class RateLimitExceeded(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = max(1, retry_after)
        super().__init__("Authentication rate limit exceeded.")


def hash_identifier(scope: str, identifier: str) -> str:
    normalized_identifier = identifier.strip().casefold()
    message = f"intentiq-auth-rate-limit:{scope}:{normalized_identifier}".encode("utf-8")
    return hmac.new(get_rate_limit_hmac_key(), message, hashlib.sha256).hexdigest()


def consume_rate_limits(db: Session, limits: tuple[RateLimit, ...], now: int | None = None) -> None:
    """Atomically reserve all rate-limit buckets or reject the request."""
    current_time = int(time.time()) if now is None else now
    retry_after = 0
    try:
        # SQLite serializes writers here, so separate API workers cannot race past a limit.
        db.execute(text("BEGIN IMMEDIATE"))
        db.execute(
            delete(AuthRateLimitBucket).where(
                AuthRateLimitBucket.window_started_at < current_time - DAY_SECONDS
            )
        )
        for limit in limits:
            bucket_hash = hash_identifier(limit.scope, limit.identifier)
            bucket = db.get(AuthRateLimitBucket, bucket_hash)
            if bucket is None or current_time - bucket.window_started_at >= limit.window_seconds:
                if bucket is None:
                    db.add(AuthRateLimitBucket(
                        bucket_hash=bucket_hash,
                        window_started_at=current_time,
                        attempt_count=1,
                    ))
                else:
                    bucket.window_started_at = current_time
                    bucket.attempt_count = 1
                continue

            if bucket.attempt_count >= limit.maximum:
                retry_after = max(
                    retry_after,
                    math.ceil(bucket.window_started_at + limit.window_seconds - current_time),
                )
            else:
                bucket.attempt_count += 1

        db.commit()
    except Exception:
        db.rollback()
        raise

    if retry_after:
        raise RateLimitExceeded(retry_after)


def reset_login_failures(db: Session, email: str) -> None:
    db.execute(
        delete(AuthRateLimitBucket).where(
            AuthRateLimitBucket.bucket_hash == hash_identifier("login_email", email)
        )
    )


def resolve_client_ip(
    request: Request,
    trusted_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] | None = None,
) -> str:
    """Use X-Forwarded-For only when the direct peer is a configured trusted proxy."""
    peer_host = request.client.host if request.client is not None else ""
    try:
        peer = ipaddress.ip_address(peer_host)
    except ValueError:
        return "unknown-client"

    networks = get_trusted_proxy_networks() if trusted_networks is None else trusted_networks
    if not any(peer in network for network in networks):
        return peer.compressed

    forwarded = request.headers.get("x-forwarded-for", "")
    if not forwarded:
        return peer.compressed
    values = [value.strip() for value in forwarded.split(",")]
    if len(values) > 16:
        return peer.compressed
    try:
        chain = [ipaddress.ip_address(value) for value in values]
    except ValueError:
        return peer.compressed

    current = peer
    for candidate in reversed(chain):
        if not any(current in network for network in networks):
            break
        current = candidate
    return current.compressed


def validate_rate_limit_configuration() -> None:
    """Fail application startup when security-critical rate-limit configuration is invalid."""
    get_rate_limit_hmac_key()
    get_trusted_proxy_networks()

