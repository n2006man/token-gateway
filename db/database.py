"""
SQLite telemetry and key management database for storing prompt compression analytics, usage logs, and API proxy keys.
"""

import sqlite3
import os
import secrets
from datetime import datetime, timezone
import logging
from typing import Optional, List, Dict, Any

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gateway_telemetry.db")


def _get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create telemetry, users_keys, and usage_logs tables if they do not exist."""
    conn = _get_connection()
    try:
        cursor = conn.cursor()
        # Legacy general telemetry table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                original_tokens INTEGER NOT NULL,
                compressed_tokens INTEGER NOT NULL,
                tokens_saved INTEGER NOT NULL,
                dollars_saved REAL NOT NULL,
                cache_hit INTEGER NOT NULL,
                compression_ratio REAL NOT NULL,
                compressed INTEGER NOT NULL
            )
        """)

        # Users & Proxy API Keys table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                api_key TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1
            )
        """)

        # Key-scoped usage logging table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS usage_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                api_key TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                original_tokens INTEGER NOT NULL,
                compressed_tokens INTEGER NOT NULL,
                tokens_saved INTEGER NOT NULL,
                cost_saved_usd REAL NOT NULL,
                cache_hit INTEGER NOT NULL,
                compression_ratio REAL NOT NULL DEFAULT 1.0,
                compressed INTEGER NOT NULL DEFAULT 1
            )
        """)

        # Safe schema migrations — add columns if not yet present
        for alter_sql in [
            "ALTER TABLE usage_logs ADD COLUMN model TEXT DEFAULT 'unknown'",
            "ALTER TABLE usage_logs ADD COLUMN latency_ms REAL DEFAULT 0.0",
        ]:
            try:
                cursor.execute(alter_sql)
            except sqlite3.OperationalError:
                pass  # Column already exists

        conn.commit()
        logger.info(f"Initialized SQLite database at {DB_PATH}")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")
    finally:
        conn.close()


def create_api_key() -> dict:
    """Generate a new sk-kinetic-... proxy API key and record it in the users_keys table."""
    init_db()
    key_str = f"sk-kinetic-{secrets.token_hex(16)}"
    now_str = datetime.now(timezone.utc).isoformat()
    conn = _get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO users_keys (api_key, created_at, is_active) VALUES (?, ?, ?)",
            (key_str, now_str, 1)
        )
        conn.commit()
        logger.info(f"Generated new API Key: {key_str[:18]}...")
        return {"api_key": key_str, "created_at": now_str, "is_active": True}
    except Exception as e:
        logger.error(f"Failed to insert new API key: {e}")
        raise
    finally:
        conn.close()


def verify_api_key(api_key: str) -> bool:
    """Verify if an API key exists in users_keys and is currently active."""
    init_db()
    if not api_key or not api_key.startswith("sk-kinetic-"):
        return False
    conn = _get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM users_keys WHERE api_key = ? AND is_active = 1 LIMIT 1",
            (api_key,)
        )
        row = cursor.fetchone()
        return row is not None
    except Exception as e:
        logger.error(f"Error verifying API key: {e}")
        return False
    finally:
        conn.close()


def list_api_keys() -> List[dict]:
    """List all registered API keys (useful for dashboard display)."""
    init_db()
    conn = _get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT api_key, created_at, is_active FROM users_keys ORDER BY id DESC")
        rows = cursor.fetchall()
        return [
            {
                "api_key": r["api_key"],
                "created_at": r["created_at"],
                "is_active": bool(r["is_active"])
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"Error listing API keys: {e}")
        return []
    finally:
        conn.close()


def log_usage(api_key: str, original_tokens: int, compressed_tokens: int, cost_saved_usd: float,
              cache_hit: bool, compressed: bool = True, model: str = "unknown", latency_ms: float = 0.0):
    """Log an authenticated execution receipt into both usage_logs and legacy telemetry tables."""
    init_db()
    tokens_saved = max(0, original_tokens - compressed_tokens)
    ratio = round(compressed_tokens / max(1, original_tokens), 2)
    now_str = datetime.now(timezone.utc).isoformat()

    conn = _get_connection()
    try:
        cursor = conn.cursor()
        # Insert into usage_logs (includes model + latency_ms)
        cursor.execute("""
            INSERT INTO usage_logs (
                api_key, timestamp, original_tokens, compressed_tokens, tokens_saved,
                cost_saved_usd, cache_hit, compression_ratio, compressed, model, latency_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            api_key, now_str, original_tokens, compressed_tokens, tokens_saved,
            cost_saved_usd, 1 if cache_hit else 0, ratio, 1 if compressed else 0,
            model, latency_ms
        ))
        # Keep legacy telemetry table synchronized
        cursor.execute("""
            INSERT INTO telemetry (
                timestamp, original_tokens, compressed_tokens, tokens_saved,
                dollars_saved, cache_hit, compression_ratio, compressed
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            now_str, original_tokens, compressed_tokens, tokens_saved,
            cost_saved_usd, 1 if cache_hit else 0, ratio, 1 if compressed else 0
        ))
        conn.commit()
    except Exception as e:
        logger.error(f"Failed to log usage: {e}")
    finally:
        conn.close()




def get_key_analytics(api_key: Optional[str] = None) -> dict:
    """
    Fetch aggregated stats (Total Tokens Saved, Total Dollars Saved, Request Count, Recent Request Logs)
    filtered by the user's API key if specified.
    """
    init_db()
    conn = _get_connection()
    try:
        cursor = conn.cursor()
        if api_key and api_key != "all" and api_key != "anonymous":
            where_clause = "WHERE api_key = ?"
            params = (api_key,)
        else:
            where_clause = ""
            params = ()

        cursor.execute(f"""
            SELECT 
                COUNT(*) as total_requests,
                SUM(original_tokens) as total_original_tokens,
                SUM(compressed_tokens) as total_compressed_tokens,
                SUM(tokens_saved) as total_tokens_saved,
                SUM(cost_saved_usd) as total_dollars_saved,
                SUM(cache_hit) as total_cache_hits
            FROM usage_logs
            {where_clause}
        """, params)
        row = cursor.fetchone()

        total_requests = row["total_requests"] or 0
        total_original_tokens = row["total_original_tokens"] or 0
        total_compressed_tokens = row["total_compressed_tokens"] or 0
        total_tokens_saved = row["total_tokens_saved"] or 0
        total_dollars_saved = round(row["total_dollars_saved"] or 0.0, 6)
        total_cache_hits = row["total_cache_hits"] or 0
        cache_hit_rate = round(total_cache_hits / max(1, total_requests), 2) if total_requests > 0 else 0.0

        cursor.execute(f"""
            SELECT timestamp, api_key, original_tokens, compressed_tokens, cost_saved_usd,
                   cache_hit, compression_ratio, compressed
            FROM usage_logs
            {where_clause}
            ORDER BY id DESC
            LIMIT 30
        """, params)
        rows = cursor.fetchall()
        recent_activity = []
        for r in rows:
            recent_activity.append({
                "timestamp": r["timestamp"],
                "api_key": r["api_key"],
                "original_tokens": r["original_tokens"],
                "compressed_tokens": r["compressed_tokens"],
                "cost_saved_usd": round(r["cost_saved_usd"], 6),
                "dollars_saved": round(r["cost_saved_usd"], 6),  # UI compatibility alias
                "cache_hit": bool(r["cache_hit"]),
                "compression_ratio": r["compression_ratio"],
                "compressed": bool(r["compressed"])
            })

        recent_activity.reverse()

        return {
            "total_requests": total_requests,
            "total_original_tokens": total_original_tokens,
            "total_compressed_tokens": total_compressed_tokens,
            "total_tokens_saved": total_tokens_saved,
            "total_dollars_saved": total_dollars_saved,
            "cost_saved_usd": total_dollars_saved,
            "cache_hit_rate": cache_hit_rate,
            "recent_activity": recent_activity,
            "filter_api_key": api_key or "all"
        }
    except Exception as e:
        logger.error(f"Failed to fetch key analytics: {e}")
        return {
            "total_requests": 0,
            "total_original_tokens": 0,
            "total_compressed_tokens": 0,
            "total_tokens_saved": 0,
            "total_dollars_saved": 0.0,
            "cost_saved_usd": 0.0,
            "cache_hit_rate": 0.0,
            "recent_activity": [],
            "filter_api_key": api_key or "all"
        }
    finally:
        conn.close()


def get_analytics_summary() -> dict:
    """Fetch aggregated metrics for the React frontend dashboard across all usage logs."""
    return get_key_analytics(api_key=None)
