import os
import secrets
import hashlib
import hmac
from datetime import datetime, time, timedelta, timezone
from typing import Optional

import bcrypt
from database import get_pool


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def generate_session_id() -> str:
    return secrets.token_urlsafe(48)


def generate_share_token() -> str:
    return secrets.token_urlsafe(32)


async def authenticate_user(username: str, password: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        user = await conn.fetchrow(
            "SELECT * FROM users WHERE username=$1 AND is_active=TRUE", username
        )
        if not user:
            return None
        if not verify_password(password, user["password_hash"]):
            return None
        return dict(user)


async def check_user_time_access(user: dict) -> bool:
    if user.get("role") == "admin":
        return True
    if user.get("access_start") is None or user.get("access_end") is None:
        return True
    now = datetime.now().time().replace(second=0, microsecond=0)
    start = user["access_start"]
    end = user["access_end"]
    if isinstance(start, str):
        start = time.fromisoformat(start)
    if isinstance(end, str):
        end = time.fromisoformat(end)
    if start <= end:
        return start <= now <= end
    else:
        return now >= start or now <= end


async def create_session(user_id: int, fingerprint: str, ip: str, ua: str, duration_minutes: Optional[int] = None) -> str:
    session_id = generate_session_id()
    pool = await get_pool()
    expires_at = None
    if duration_minutes:
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=duration_minutes)
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO sessions (id, user_id, fingerprint, ip_address, user_agent, expires_at)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            session_id, user_id, fingerprint, ip, ua, expires_at
        )
    return session_id


async def get_session(session_id: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT s.*, u.username, u.role, u.is_active, u.access_start, u.access_end, u.session_duration_minutes
               FROM sessions s JOIN users u ON s.user_id = u.id
               WHERE s.id=$1 AND s.is_active=TRUE""",
            session_id
        )
        if not row:
            return None
        d = dict(row)
        # Check if session expired by duration
        if d.get("expires_at"):
            now = datetime.now(timezone.utc)
            exp = d["expires_at"]
            if hasattr(exp, "tzinfo") and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if now > exp:
                await invalidate_session(session_id)
                return None
        return d


async def get_session_seconds_left(session: dict) -> Optional[int]:
    if not session.get("expires_at"):
        return None
    now = datetime.now(timezone.utc)
    exp = session["expires_at"]
    if hasattr(exp, "tzinfo") and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    diff = (exp - now).total_seconds()
    return max(0, int(diff))


async def update_session_activity(session_id: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE sessions SET last_active=NOW() WHERE id=$1", session_id
        )


async def invalidate_session(session_id: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE sessions SET is_active=FALSE WHERE id=$1", session_id
        )


async def invalidate_user_sessions(user_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE sessions SET is_active=FALSE WHERE user_id=$1", user_id
        )


async def get_active_sessions() -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT s.id, s.user_id, s.fingerprint, s.ip_address, s.user_agent,
                      s.created_at, s.last_active, s.expires_at, u.username, u.role
               FROM sessions s JOIN users u ON s.user_id = u.id
               WHERE s.is_active=TRUE
               ORDER BY s.last_active DESC"""
        )
        return [dict(r) for r in rows]


async def get_user_active_session_count(user_id: int) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT COUNT(*) as cnt FROM sessions WHERE user_id=$1 AND is_active=TRUE",
            user_id
        )
        return row["cnt"]
