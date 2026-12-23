"""Persistent settings in PostgreSQL."""
import logging
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

log = logging.getLogger("Settings")
_cache: dict[str, int] = {}


def clean_url(raw):
    # accepts: psql 'postgresql://...', quotes, spaces, channel_binding
    match = re.search(r"postgres(?:ql)?://[^\s'\"]+", raw)
    if not match:
        return ""
    parts = urlsplit(match.group(0))
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "channel_binding"]
    return urlunsplit(parts._replace(query=urlencode(query)))


RAW = os.getenv("DATABASE_URL", "")
URL = clean_url(RAW)


async def _query(sql, *args):
    conn = await asyncpg.connect(URL, timeout=15)
    try:
        await conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value BIGINT NOT NULL)")
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


async def load():
    if not URL:
        log.error("DATABASE_URL %s", "is not a postgresql:// link" if RAW else "is missing")
        return
    try:
        for row in await _query("SELECT key, value FROM settings"):
            _cache[row["key"]] = row["value"]
        log.info("Database OK, loaded %d settings", len(_cache))
    except Exception as e:
        log.error("Settings load failed: %s: %s", type(e).__name__, e)


def get(key, default=None):
    return _cache.get(key, default)


async def put(key, value) -> bool:
    """True only if saved permanently (memory is updated either way)."""
    _cache[key] = value
    if not URL:
        return False
    try:
        await _query("INSERT INTO settings (key, value) VALUES ($1, $2) "
                     "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", key, value)
        return True
    except Exception as e:
        log.error("Settings save failed: %s: %s", type(e).__name__, e)
        return False


