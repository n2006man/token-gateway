"""
Lightweight SQLite storage for usage analytics.

Uses the stdlib ``sqlite3`` module — no extra dependencies required.
The database file is created at ``./gateway_usage.db`` on first access.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Database path (next to main.py)
# ---------------------------------------------------------------------------
_DB_PATH = Path("./gateway_usage.db")

# Thread-local connections — sqlite3 objects can't cross threads.
_local = threading.local()


def _get_connection() -> sqlite3.Connection:
    """Return a thread-local SQLite connection, creating it if needed."""
    conn: sqlite3.Connection | None = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(str(_DB_PATH))
        conn.row_factory = sqlite3.Row       # dict-like access
        conn.execute("PRAGMA journal_mode=WAL")  # faster concurrent reads
        _local.conn = conn
    return conn


@contextmanager
def _cursor():
    """Yield a cursor that auto-commits on success."""
    conn = _get_connection()
    cur = conn.cursor()
    try:
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()


# ---------------------------------------------------------------------------
# Schema bootstrap — called once at import time
# ---------------------------------------------------------------------------

def _init_schema() -> None:
    """Create the usage_logs table if it doesn't exist yet."""
    with _cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS usage_logs (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp         TEXT    NOT NULL,
                original_tokens   INTEGER NOT NULL,
                compressed_tokens INTEGER NOT NULL,
                dollars_saved     REAL    NOT NULL DEFAULT 0.0,
                cache_hit         INTEGER NOT NULL DEFAULT 0,
                compression_ratio REAL    NOT NULL DEFAULT 1.0,
                compressed        INTEGER NOT NULL DEFAULT 1
            )
        """)
    logger.info("SQLite database ready at %s", _DB_PATH.resolve())


_init_schema()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def log_usage(
    *,
    original_tokens: int,
    compressed_tokens: int,
    dollars_saved: float,
    cache_hit: bool,
    compression_ratio: float,
    compressed: bool,
) -> None:
    """Insert a single usage row after a chat completion request."""
    now = datetime.now(timezone.utc).isoformat()
    with _cursor() as cur:
        cur.execute(
            """
            INSERT INTO usage_logs
                (timestamp, original_tokens, compressed_tokens,
                 dollars_saved, cache_hit, compression_ratio, compressed)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                original_tokens,
                compressed_tokens,
                dollars_saved,
                int(cache_hit),
                compression_ratio,
                int(compressed),
            ),
        )


def get_summary() -> Dict[str, Any]:
    """
    Aggregate analytics summary for the dashboard.

    Returns a dict with:
        total_requests, total_original_tokens, total_compressed_tokens,
        total_tokens_saved, total_dollars_saved, cache_hit_rate,
        recent_activity (last 10 entries).
    """
    with _cursor() as cur:
        # ---- Aggregates ---------------------------------------------------
        cur.execute("""
            SELECT
                COUNT(*)                       AS total_requests,
                COALESCE(SUM(original_tokens),   0) AS total_original_tokens,
                COALESCE(SUM(compressed_tokens), 0) AS total_compressed_tokens,
                COALESCE(SUM(original_tokens - compressed_tokens), 0) AS total_tokens_saved,
                COALESCE(SUM(dollars_saved),     0.0) AS total_dollars_saved,
                COALESCE(SUM(cache_hit),         0) AS total_cache_hits
            FROM usage_logs
        """)
        row = cur.fetchone()

        total_requests = row["total_requests"]
        total_cache_hits = row["total_cache_hits"]
        cache_hit_rate = (
            round(total_cache_hits / total_requests * 100, 2)
            if total_requests > 0
            else 0.0
        )

        # ---- Recent activity (last 10) ------------------------------------
        cur.execute("""
            SELECT timestamp, original_tokens, compressed_tokens,
                   dollars_saved, cache_hit, compression_ratio, compressed
            FROM usage_logs
            ORDER BY id DESC
            LIMIT 10
        """)
        recent = [
            {
                "timestamp": r["timestamp"],
                "original_tokens": r["original_tokens"],
                "compressed_tokens": r["compressed_tokens"],
                "dollars_saved": r["dollars_saved"],
                "cache_hit": bool(r["cache_hit"]),
                "compression_ratio": r["compression_ratio"],
                "compressed": bool(r["compressed"]),
            }
            for r in cur.fetchall()
        ]

    return {
        "total_requests": total_requests,
        "total_original_tokens": row["total_original_tokens"],
        "total_compressed_tokens": row["total_compressed_tokens"],
        "total_tokens_saved": row["total_tokens_saved"],
        "total_dollars_saved": round(row["total_dollars_saved"], 6),
        "cache_hit_rate": cache_hit_rate,
        "recent_activity": recent,
    }
