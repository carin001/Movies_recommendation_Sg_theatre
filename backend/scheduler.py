"""Daily catalogue refresh.

Design constraints this has to respect:

* The app may run **more than one replica**. A naive in-process timer means every pod
  fires at the same moment and multiplies TMDB traffic (and their database writes).
  So the schedule is cooperatively claimed through the database: whichever process wins
  the claim does the refresh, the others skip. The claim is an UPDATE with a time guard,
  which is atomic on MySQL/OceanBase, so no distributed lock service is needed.
* A process restarted mid-refresh must not leave the schedule wedged. The claim carries
  a deadline rather than a "running" flag, so a crashed holder simply goes stale and the
  next due check takes over.
* A failed refresh must not be retried in a tight loop, nor silence the schedule for a
  whole day. On failure we record the attempt time only, so the next check retries after
  a short backoff, capped to avoid hammering TMDB.

Nothing here blocks requests: the loop sleeps and works in the background.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
from datetime import datetime, timedelta

import db

log = logging.getLogger("cine.scheduler")

# How often the loop wakes to consider a refresh. This is not the refresh interval —
# it bounds how late a scheduled refresh can start, and how quickly a retry happens.
CHECK_INTERVAL = timedelta(minutes=10)

# A successful refresh makes the slate fresh until this long after it started.
FRESH_FOR = timedelta(hours=24)

# After a failed attempt, wait this long before trying again.
RETRY_AFTER = timedelta(minutes=30)

# The claim is allowed to stay held for this long. Refresh currently takes seconds;
# the margin covers a slow TMDB. Past it, another replica may take over, which also
# makes a crashed holder recoverable without manual intervention.
CLAIM_LEASE = timedelta(minutes=15)


def _enabled() -> bool:
    # Off by default in local dev, where a background poller is just noise; the
    # platform sets ENABLE_DAILY_REFRESH, and an explicit "false"/"0"/"no" disables it
    # anywhere.
    raw = os.getenv("ENABLE_DAILY_REFRESH", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return bool(raw) or bool(os.getenv("DATABASE_URL"))


def _now() -> datetime:
    return datetime.utcnow()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


async def _read(key: str) -> datetime | None:
    return _parse(await _read_raw(key))


async def _write(key: str, value: datetime) -> None:
    stamp = value.isoformat(timespec="seconds")
    await db.execute(
        "INSERT INTO app_metadata (meta_key, meta_value) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE meta_value = %s, updated_at = NOW()",
        (key, stamp, stamp),
    )


def _is_due(last_success: datetime | None, last_attempt: datetime | None, now: datetime) -> bool:
    if last_success is not None and now < last_success + FRESH_FOR:
        return False
    if last_attempt is not None and now < last_attempt + RETRY_AFTER:
        return False
    return True


async def _claim(now: datetime) -> bool:
    """Atomically take the refresh slot. True if this process should do the work.

    The stolen lease is written as `<deadline>|<token>` and then read back: we hold the
    slot only if the value we read is the token *we* wrote. That is deliberately not
    based on the UPDATE's affected-row count, because MySQL reports *changed* rows by
    default — writing a value equal to the existing one reports 0 rows, which would make
    a legitimate claim look like a loss. Reading back our own token is unambiguous on any
    engine and across replicas.

    The UPDATE only matches when the lease has expired, so exactly one caller can win.
    """
    token = secrets.token_hex(8)
    deadline = now + CLAIM_LEASE
    mine = f"{deadline.isoformat(timespec='seconds')}|{token}"

    try:
        await db.execute(
            "UPDATE app_metadata SET meta_value = %s, updated_at = NOW() "
            "WHERE meta_key = %s "
            "AND (meta_value IS NULL OR meta_value < %s)",
            (mine, "refresh_claim", now.isoformat(timespec="seconds")),
        )
    except Exception:
        log.warning("could not claim the refresh slot", exc_info=True)
        return False

    if await _read_raw("refresh_claim") == mine:
        return True

    # No row yet (first ever run) — try to insert it; a duplicate means someone else won.
    try:
        await db.execute(
            "INSERT INTO app_metadata (meta_key, meta_value) VALUES (%s, %s)",
            ("refresh_claim", mine),
        )
    except Exception:
        return False
    return await _read_raw("refresh_claim") == mine


async def _read_raw(key: str) -> str | None:
    row = await db.fetch_one(
        "SELECT meta_value FROM app_metadata WHERE meta_key = %s", (key,)
    )
    return row[0] if row else None


async def refresh_once(force: bool = False) -> dict:
    """Run the shared refresh dance: claim, refresh, record outcome."""
    from main import refresh_catalogue  # local import: main imports this module

    now = _now()
    if not force:
        last_success = await _read("refresh_last_success")
        last_attempt = await _read("refresh_last_attempt")
        if not _is_due(last_success, last_attempt, now):
            return {"ran": False, "reason": "not due"}
        if not await _claim(now):
            return {"ran": False, "reason": "claimed by another replica"}

    await _write("refresh_last_attempt", now)
    try:
        count = await refresh_catalogue()
    except Exception as exc:
        log.warning("scheduled catalogue refresh failed: %s", exc, exc_info=True)
        # Record attempt only, so the retry backoff applies and the schedule is never
        # silenced for the rest of the day by one failure.
        return {"ran": False, "reason": f"failed: {exc}"}

    finished = _now()
    await _write("refresh_last_success", finished)
    log.info("scheduled catalogue refresh: %s films", count)
    return {"ran": True, "count": count}


async def loop() -> None:
    """Wake periodically and refresh when due. Never raises."""
    if not _enabled():
        log.info("daily catalogue refresh disabled")
        return
    if not db.available():
        log.info("daily catalogue refresh idle: no database")
        return

    log.info("daily catalogue refresh started (checks every %s)", CHECK_INTERVAL)
    while True:
        try:
            result = await refresh_once()
            if result.get("ran"):
                log.info("refresh completed: %s", result)
        except asyncio.CancelledError:
            raise
        except Exception:
            # The loop must outlive any single failure.
            log.warning("refresh loop error", exc_info=True)
        try:
            await asyncio.sleep(CHECK_INTERVAL.total_seconds())
        except asyncio.CancelledError:
            raise