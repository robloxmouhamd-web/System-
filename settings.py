"""Persistent key/value settings (Postgres). Without DATABASE_URL: memory only."""
import logging, os, re
import asyncpg

log = logging.getLogger("Settings")
URL = re.sub(r"[?&]channel_binding=\w+", "", os.getenv("DATABASE_URL", ""))
_cache: dict[str, int] = {}


async def _query(sql, *args):
    conn = await asyncpg.connect(URL, timeout=15)
    try:
        await conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value BIGINT NOT NULL)")
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


async def load():
    if not URL:
        log.warning("DATABASE_URL missing: settings will reset on restart")
        return
    try:
        for row in await _query("SELECT key, value FROM settings"):
            _cache[row["key"]] = row["value"]
    except Exception as e:
        log.error("Settings load failed: %s", e)


def get(key, default=None):
    return _cache.get(key, default)


async def put(key, value) -> bool:
    """True only if saved permanently."""
    _cache[key] = value
    if not URL:
        return False
    try:
        await _query("INSERT INTO settings VALUES ($1, $2) ON CONFLICT (key) DO UPDATE SET value = $2", key, value)
        return True
    except Exception as e:
        log.error("Settings save failed: %s", e)
        return False
