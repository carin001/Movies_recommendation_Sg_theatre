"""OceanBase (MySQL-wire) access. DDL lives in resources/db/migration/ — never here."""
import os
from urllib.parse import unquote, urlparse

import asyncmy

_pool = None


def dsn() -> dict:
    # DATABASE_URL looks like: mysql://user%40tenant:password@host:2881/dbname
    u = urlparse(os.environ["DATABASE_URL"])
    return {
        "host": u.hostname,
        "port": u.port or 2881,
        "user": unquote(u.username or ""),
        "password": unquote(u.password or ""),
        "db": (u.path or "/").lstrip("/"),
    }


async def connect() -> None:
    global _pool
    if _pool is None and os.getenv("DATABASE_URL"):
        _pool = await asyncmy.create_pool(**dsn(), autocommit=True, maxsize=8)


async def disconnect() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        await _pool.wait_closed()
        _pool = None


def available() -> bool:
    return _pool is not None


def pool():
    if _pool is None:
        raise RuntimeError("DATABASE_URL is not set — the app runs in read-only demo mode")
    return _pool


async def fetch_all(sql: str, args: tuple = ()) -> list[tuple]:
    async with pool().acquire() as conn, conn.cursor() as cur:
        await cur.execute(sql, args)
        return list(await cur.fetchall())


async def fetch_one(sql: str, args: tuple = ()) -> tuple | None:
    async with pool().acquire() as conn, conn.cursor() as cur:
        await cur.execute(sql, args)
        return await cur.fetchone()


async def execute(sql: str, args: tuple = ()) -> int:
    async with pool().acquire() as conn, conn.cursor() as cur:
        await cur.execute(sql, args)
        return cur.rowcount