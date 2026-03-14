import os
import shutil
import asyncio
import aiofiles
import secrets
import mimetypes
from pathlib import Path
from typing import Optional, List
from datetime import datetime

from database import get_pool
from auth import generate_share_token

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/home/runner/workspace/cloudvault/uploads")


def get_mime_type(file_path: str) -> str:
    mime, _ = mimetypes.guess_type(file_path)
    if not mime:
        try:
            import magic
            mime = magic.from_file(file_path, mime=True)
        except Exception:
            mime = "application/octet-stream"
    return mime or "application/octet-stream"


def can_preview(mime: str) -> bool:
    return (mime.startswith("image/") or
            mime.startswith("text/") or
            mime == "application/pdf" or
            mime.startswith("video/") or
            mime.startswith("audio/") or
            mime in ("application/javascript", "application/json"))


def get_disk_free(path: str = "/") -> int:
    stat = shutil.disk_usage(path)
    return stat.free


def get_disk_total(path: str = "/") -> int:
    stat = shutil.disk_usage(path)
    return stat.total


def get_disk_used(path: str = "/") -> int:
    stat = shutil.disk_usage(path)
    return stat.used


def human_size(size: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} PB"


def safe_join(base: str, *paths: str) -> str:
    base = os.path.realpath(base)
    result = os.path.realpath(os.path.join(base, *paths))
    if not result.startswith(base):
        raise ValueError("Path traversal detected")
    return result


async def list_files(user_id: int, parent_path: str, is_admin: bool) -> List[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_admin:
            rows = await conn.fetch(
                """SELECT f.*, u.username as owner_name FROM files f
                   JOIN users u ON f.user_id = u.id
                   WHERE f.parent_path=$1
                   ORDER BY f.is_folder DESC, f.name ASC""",
                parent_path
            )
        else:
            rows = await conn.fetch(
                """SELECT f.*, u.username as owner_name FROM files f
                   JOIN users u ON f.user_id = u.id
                   WHERE f.parent_path=$1 AND (f.user_id=$2 OR f.is_private=FALSE)
                   AND f.is_private=FALSE
                   ORDER BY f.is_folder DESC, f.name ASC""",
                parent_path, user_id
            )
        result = []
        for r in rows:
            d = dict(r)
            d["human_size"] = human_size(d["size"]) if not d["is_folder"] else ""
            d["can_preview"] = can_preview(d["mime_type"])
            d["created_at"] = d["created_at"].isoformat() if d["created_at"] else ""
            d["updated_at"] = d["updated_at"].isoformat() if d["updated_at"] else ""
            result.append(d)
        return result


async def list_folders(user_id: int, parent_path: str, is_admin: bool) -> List[dict]:
    """List only folders for upload destination selection."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_admin:
            rows = await conn.fetch(
                "SELECT id, name, path FROM files WHERE is_folder=TRUE ORDER BY name",
            )
        else:
            rows = await conn.fetch(
                "SELECT id, name, path FROM files WHERE is_folder=TRUE AND user_id=$1 ORDER BY name",
                user_id
            )
        return [dict(r) for r in rows]


async def create_folder(user_id: int, name: str, parent_path: str) -> dict:
    pool = await get_pool()
    clean_name = name.strip("/").replace("/", "_")
    if parent_path.endswith("/"):
        path = f"{parent_path}{clean_name}/"
    else:
        path = f"{parent_path}/{clean_name}/"

    abs_path = safe_join(UPLOAD_DIR, path.lstrip("/"))
    os.makedirs(abs_path, exist_ok=True)

    async with pool.acquire() as conn:
        existing = await conn.fetchrow("SELECT id FROM files WHERE path=$1", path)
        if existing:
            return {"name": clean_name, "path": path, "id": existing["id"]}
        row = await conn.fetchrow(
            """INSERT INTO files (user_id, name, path, parent_path, mime_type, is_folder, size)
               VALUES ($1, $2, $3, $4, 'folder', TRUE, 0) RETURNING *""",
            user_id, clean_name, path, parent_path
        )
        return dict(row)


async def create_text_file(user_id: int, name: str, parent_path: str, content: str = "") -> dict:
    pool = await get_pool()
    if "." not in name:
        name = name + ".txt"
    clean_name = name.strip("/").replace("/", "_")
    if parent_path.endswith("/"):
        path = f"{parent_path}{clean_name}"
    else:
        path = f"{parent_path}/{clean_name}"

    abs_path = safe_join(UPLOAD_DIR, path.lstrip("/"))
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)

    async with aiofiles.open(abs_path, "w", encoding="utf-8") as f:
        await f.write(content)

    size = os.path.getsize(abs_path)
    mime = get_mime_type(abs_path) or "text/plain"

    async with pool.acquire() as conn:
        existing = await conn.fetchrow("SELECT id FROM files WHERE path=$1", path)
        if existing:
            row = await conn.fetchrow(
                "UPDATE files SET size=$1, updated_at=NOW() WHERE path=$2 RETURNING *",
                size, path
            )
        else:
            row = await conn.fetchrow(
                """INSERT INTO files (user_id, name, path, parent_path, mime_type, size)
                   VALUES ($1, $2, $3, $4, $5, $6) RETURNING *""",
                user_id, clean_name, path, parent_path, mime, size
            )
        return dict(row)


async def save_uploaded_file(user_id: int, filename: str, parent_path: str, data: bytes) -> dict:
    pool = await get_pool()
    clean_name = filename.replace("/", "_")
    if parent_path.endswith("/"):
        path = f"{parent_path}{clean_name}"
    else:
        path = f"{parent_path}/{clean_name}"

    abs_path = safe_join(UPLOAD_DIR, path.lstrip("/"))
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)

    async with aiofiles.open(abs_path, "wb") as f:
        await f.write(data)

    size = len(data)
    mime = get_mime_type(abs_path)

    async with pool.acquire() as conn:
        existing = await conn.fetchrow("SELECT id FROM files WHERE path=$1 AND user_id=$2", path, user_id)
        if existing:
            row = await conn.fetchrow(
                "UPDATE files SET size=$1, mime_type=$2, updated_at=NOW() WHERE path=$3 AND user_id=$4 RETURNING *",
                size, mime, path, user_id
            )
        else:
            row = await conn.fetchrow(
                """INSERT INTO files (user_id, name, path, parent_path, mime_type, size)
                   VALUES ($1, $2, $3, $4, $5, $6) RETURNING *""",
                user_id, clean_name, path, parent_path, mime, size
            )
        return dict(row)


async def delete_file(file_id: int, user_id: int, is_admin: bool) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_admin:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1", file_id)
        else:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1 AND user_id=$2", file_id, user_id)
        if not row:
            return False
        abs_path = safe_join(UPLOAD_DIR, row["path"].lstrip("/"))
        try:
            if row["is_folder"]:
                shutil.rmtree(abs_path, ignore_errors=True)
                prefix = row["path"]
                await conn.execute(
                    "DELETE FROM files WHERE path LIKE $1 OR id=$2",
                    f"{prefix}%", file_id
                )
            else:
                if os.path.exists(abs_path):
                    os.remove(abs_path)
                await conn.execute("DELETE FROM files WHERE id=$1", file_id)
        except Exception:
            pass
        return True


async def rename_file(file_id: int, new_name: str, user_id: int, is_admin: bool) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_admin:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1", file_id)
        else:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1 AND user_id=$2", file_id, user_id)
        if not row:
            return None

        clean_name = new_name.strip("/").replace("/", "_")
        old_path = row["path"]
        parent = row["parent_path"]
        if parent.endswith("/"):
            new_path = f"{parent}{clean_name}"
        else:
            new_path = f"{parent}/{clean_name}"
        if row["is_folder"]:
            new_path += "/"

        old_abs = safe_join(UPLOAD_DIR, old_path.lstrip("/"))
        new_abs = safe_join(UPLOAD_DIR, new_path.lstrip("/"))
        try:
            if os.path.exists(old_abs):
                os.rename(old_abs, new_abs)
        except Exception:
            pass

        updated = await conn.fetchrow(
            "UPDATE files SET name=$1, path=$2, updated_at=NOW() WHERE id=$3 RETURNING *",
            clean_name, new_path, file_id
        )
        return dict(updated) if updated else None


async def get_file_by_id(file_id: int) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM files WHERE id=$1", file_id)
        return dict(row) if row else None


async def get_file_by_share_token(token: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM files WHERE share_token=$1", token)
        return dict(row) if row else None


async def toggle_private(file_id: int, user_id: int, is_admin: bool) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_admin:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1", file_id)
        else:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1 AND user_id=$2", file_id, user_id)
        if not row:
            return None
        new_val = not row["is_private"]
        updated = await conn.fetchrow(
            "UPDATE files SET is_private=$1, updated_at=NOW() WHERE id=$2 RETURNING *",
            new_val, file_id
        )
        return dict(updated) if updated else None


async def generate_share_link(file_id: int, user_id: int, is_admin: bool) -> Optional[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_admin:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1", file_id)
        else:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1 AND user_id=$2", file_id, user_id)
        if not row:
            return None
        if row["share_token"]:
            return row["share_token"]
        token = generate_share_token()
        await conn.execute(
            "UPDATE files SET share_token=$1 WHERE id=$2", token, file_id
        )
        return token


async def read_file_content(file_id: int) -> Optional[str]:
    row = await get_file_by_id(file_id)
    if not row:
        return None
    abs_path = safe_join(UPLOAD_DIR, row["path"].lstrip("/"))
    if not os.path.exists(abs_path):
        return None
    try:
        async with aiofiles.open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            return await f.read()
    except Exception:
        return None


async def write_file_content(file_id: int, content: str, user_id: int, is_admin: bool) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_admin:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1", file_id)
        else:
            row = await conn.fetchrow("SELECT * FROM files WHERE id=$1 AND user_id=$2", file_id, user_id)
        if not row:
            return False
    abs_path = safe_join(UPLOAD_DIR, row["path"].lstrip("/"))
    try:
        async with aiofiles.open(abs_path, "w", encoding="utf-8") as f:
            await f.write(content)
        size = os.path.getsize(abs_path)
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE files SET size=$1, updated_at=NOW() WHERE id=$2", size, file_id
            )
        return True
    except Exception:
        return False


async def get_all_users() -> List[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, username, role, is_active, access_start, access_end, session_duration_minutes, created_at FROM users ORDER BY id"
        )
        result = []
        for r in rows:
            d = dict(r)
            d["created_at"] = d["created_at"].isoformat() if d["created_at"] else ""
            d["access_start"] = str(d["access_start"]) if d["access_start"] else ""
            d["access_end"] = str(d["access_end"]) if d["access_end"] else ""
            d["session_duration_minutes"] = d.get("session_duration_minutes")
            result.append(d)
        return result


async def create_user(username: str, password: str, role: str = "user",
                       access_start: str = None, access_end: str = None,
                       session_duration_minutes: int = None) -> dict:
    from auth import hash_password
    pool = await get_pool()
    async with pool.acquire() as conn:
        pw = hash_password(password)
        row = await conn.fetchrow(
            """INSERT INTO users (username, password_hash, role, access_start, access_end, session_duration_minutes)
               VALUES ($1, $2, $3, $4, $5, $6)
               RETURNING id, username, role, is_active, access_start, access_end, session_duration_minutes""",
            username, pw, role,
            access_start or None,
            access_end or None,
            session_duration_minutes
        )
        d = dict(row)
        d["access_start"] = str(d["access_start"]) if d["access_start"] else ""
        d["access_end"] = str(d["access_end"]) if d["access_end"] else ""
        return d


async def update_user(user_id: int, **kwargs) -> Optional[dict]:
    from auth import hash_password
    pool = await get_pool()
    allowed = ["is_active", "role", "access_start", "access_end", "session_duration_minutes"]
    sets = []
    vals = []
    idx = 1
    for k, v in kwargs.items():
        if k in allowed:
            sets.append(f"{k}=${idx}")
            vals.append(v if v != "" else None)
            idx += 1
    if "password" in kwargs:
        sets.append(f"password_hash=${idx}")
        vals.append(hash_password(kwargs["password"]))
        idx += 1
    if not sets:
        return None
    vals.append(user_id)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"UPDATE users SET {', '.join(sets)}, updated_at=NOW() WHERE id=${idx} RETURNING id, username, role, is_active, access_start, access_end, session_duration_minutes",
            *vals
        )
        if not row:
            return None
        d = dict(row)
        d["access_start"] = str(d["access_start"]) if d["access_start"] else ""
        d["access_end"] = str(d["access_end"]) if d["access_end"] else ""
        return d


async def delete_user(user_id: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM users WHERE id=$1 AND role != 'admin'", user_id)
        return True
