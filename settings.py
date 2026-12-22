import asyncio
import logging
import os
import re
import asyncpg

log = logging.getLogger("Settings")
_raw_url = os.getenv("DATABASE_URL", "")
URL = re.sub(r"(\?channel_binding=[^&]*|&channel_binding=[^&]*)", "", _raw_url)
_cache: dict[str, int] = {}


async def _query(sql: str, *args):
    conn = await asyncpg.connect(URL, timeout=15)
    try:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value BIGINT NOT NULL)"
        )
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


async def load():
    if not URL:
        log.warning("DATABASE_URL missing: settings will reset on restart")
        return
    try:
        rows = await _query("SELECT key, value FROM settings")
        for row in rows:
            _cache[row["key"]] = row["value"]
    except Exception as e:
        log.error("Settings load failed: %s", e)


def get(key: str, default=None):
    return _cache.get(key, default)


async def put(key: str, value: int) -> bool:
    """True only if saved permanently."""
    _cache[key] = value
    if not URL:
        return False
    try:
        await _query(
            "INSERT INTO settings (key, value) VALUES ($1, $2) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            key,
            value,
        )
        return True
    except Exception as e:
        log.error("Settings save failed: %s", e)
        return False

