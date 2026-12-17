"""Per-IP rate limits, kept in Postgres.

Fixed windows: each visitor gets `limit` requests per window (an hour), counted
in one row per (bucket, visitor, window). It is the simplest scheme that works
across several API processes, because the count lives in the shared database.

The visitor is identified by a keyed hash of their IP address, so the table
never holds an address in readable form, and rows are deleted once their
window has passed.
"""

import hashlib
import hmac
import ipaddress
import secrets
import time
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import RateLimitHit

# Used when RATE_LIMIT_SALT is not set. It changes on every start, which is
# fine for one process. Several API processes need the same salt: set the variable.
_PROCESS_SALT = secrets.token_hex(16)


@dataclass(frozen=True)
class Rule:
    bucket: str
    limit: int  # 0 turns the rule off
    window_seconds: int = 3600


def client_ip(request: Request, trusted_proxy_hops: int) -> str:
    """The address of the visitor, as far as it can be trusted.

    Anyone can send an X-Forwarded-For header, so it is only believed for the
    proxies we run ourselves. Each proxy appends the address it received the
    request from, so with N trusted proxies the visitor is the Nth from the right.
    """
    peer = request.client.host if request.client else "unknown"
    if trusted_proxy_hops <= 0:
        return peer
    forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",")]
    forwarded = [part for part in forwarded if part]
    if len(forwarded) < trusted_proxy_hops:
        return peer
    return forwarded[-trusted_proxy_hops]


def subject_for(ip: str, salt: str) -> str:
    """A stable, non-reversible id for an address."""
    try:
        address = ipaddress.ip_address(ip)
        if address.version == 6:
            # One home or phone usually holds a whole /64, so limit the block.
            ip = str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address)
    except ValueError:
        pass  # not an address (for example the test client): hash it as it is
    return hmac.new(salt.encode(), ip.encode(), hashlib.sha256).hexdigest()[:32]


def hit(session: Session, rule: Rule, subject: str, now: float | None = None) -> int | None:
    """Count one request. Returns None if allowed, or the seconds to wait if not."""
    if rule.limit <= 0:
        return None
    now = time.time() if now is None else now
    window_start = int(now // rule.window_seconds) * rule.window_seconds
    where = (
        RateLimitHit.bucket == rule.bucket,
        RateLimitHit.subject == subject,
        RateLimitHit.window_start == window_start,
    )
    add_one = update(RateLimitHit).where(*where).values(count=RateLimitHit.count + 1)

    if session.execute(add_one).rowcount == 0:
        # First request in this window: create the row. If another request
        # created it a moment ago the insert fails, and we add one instead.
        try:
            with session.begin_nested():
                session.add(
                    RateLimitHit(
                        bucket=rule.bucket, subject=subject, window_start=window_start, count=1
                    )
                )
        except IntegrityError:
            session.execute(add_one)
    count = session.scalar(select(RateLimitHit.count).where(*where)) or 0
    session.commit()

    if count > rule.limit:
        return max(1, int(window_start + rule.window_seconds - now))
    return None


def check(request: Request, session: Session, settings: Settings, rule: Rule) -> int | None:
    salt = settings.rate_limit_salt.get_secret_value() if settings.rate_limit_salt else None
    subject = subject_for(client_ip(request, settings.trusted_proxy_hops), salt or _PROCESS_SALT)
    return hit(session, rule, subject)


def delete_old(session: Session, older_than_seconds: int = 2 * 3600) -> int:
    cutoff = int(time.time()) - older_than_seconds
    result = session.execute(delete(RateLimitHit).where(RateLimitHit.window_start < cutoff))
    session.commit()
    return result.rowcount or 0
