import os
import asyncpg
import asyncio
from typing import Optional, Any

DATABASE_URL = os.environ.get("DATABASE_URL", "")

_pool: Optional[asyncpg.Pool] = None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DATABASE_URL, min_size=2, max_size=10)
    return _pool


async def close_pool():
    global _pool
    if _pool:
        await _pool.close()
        _pool = None


async def init_db():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username VARCHAR(64) UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role VARCHAR(16) NOT NULL DEFAULT 'user',
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                access_start TIME,
                access_end TIME,
                session_duration_minutes INTEGER,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
            )
        """)

        # Migrate existing table
        try:
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS session_duration_minutes INTEGER")
        except Exception:
            pass

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id VARCHAR(128) PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                fingerprint TEXT,
                ip_address TEXT,
                user_agent TEXT,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                last_active TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                expires_at TIMESTAMP WITH TIME ZONE,
                is_active BOOLEAN NOT NULL DEFAULT TRUE
            )
        """)

        # Migrate existing sessions table
        try:
            await conn.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE")
        except Exception:
            pass

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS files (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name VARCHAR(512) NOT NULL,
                path TEXT NOT NULL UNIQUE,
                parent_path TEXT NOT NULL DEFAULT '/',
                size BIGINT NOT NULL DEFAULT 0,
                mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                is_folder BOOLEAN NOT NULL DEFAULT FALSE,
                is_private BOOLEAN NOT NULL DEFAULT FALSE,
                share_token VARCHAR(64),
                created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS files_parent_path_idx ON files(parent_path);
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS files_user_id_idx ON files(user_id);
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS files_share_token_idx ON files(share_token);
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS sessions_user_id_idx ON sessions(user_id);
        """)

        existing = await conn.fetchrow("SELECT id FROM users WHERE username='admin'")
        if not existing:
            from auth import hash_password
            pw = hash_password("admin123")
            await conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES ($1, $2, 'admin')",
                "admin", pw
            )
            print("[DB] Admin user created: admin / admin123")

    print("[DB] Database initialized successfully")
