"""
Quick smoke-test for the Token Gateway backend.

Usage:
    python test_ping.py          # while the server is running on :8000
"""

import httpx
import json
import sys


BASE = "http://localhost:8000"

SAMPLE_PROMPT = (
    "Explain the differences between supervised and unsupervised machine learning. "
    "Include examples of algorithms used in each category and describe scenarios "
    "where one approach might be preferred over the other. Also discuss semi-supervised "
    "learning and how it bridges the gap between the two main paradigms."
)


def main():
    print("=" * 60)
    print("  Token Gateway — Smoke Test")
    print("=" * 60)

    # ---- Health check -----------------------------------------------------
    print("\n[1/3] GET /health")
    r = httpx.get(f"{BASE}/health", timeout=10)
    r.raise_for_status()
    print(f"  ✓ {r.json()}")

    # ---- First call (cache miss expected) ---------------------------------
    print("\n[2/3] POST /api/v1/generate  (expect cache_hit=false)")
    payload = {"prompt": SAMPLE_PROMPT, "target_compression": 0.4}
    r = httpx.post(f"{BASE}/api/v1/generate", json=payload, timeout=120)
    r.raise_for_status()
    data = r.json()
    print(json.dumps(data, indent=2))
    assert data["cache_hit"] is False, "Expected cache miss on first call!"
    print("  ✓ Cache miss confirmed.")

    # ---- Second call (cache hit expected) ---------------------------------
    print("\n[3/3] POST /api/v1/generate  (expect cache_hit=true)")
    r = httpx.post(f"{BASE}/api/v1/generate", json=payload, timeout=30)
    r.raise_for_status()
    data = r.json()
    print(json.dumps(data, indent=2))
    assert data["cache_hit"] is True, "Expected cache hit on second call!"
    print("  ✓ Cache hit confirmed.")

    print("\n" + "=" * 60)
    print("  All checks passed ✓")
    print("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except httpx.ConnectError:
        print(
            "\n✗ Could not connect to the server. "
            "Make sure it is running on http://localhost:8000",
            file=sys.stderr,
        )
        sys.exit(1)
    except AssertionError as e:
        print(f"\n✗ Assertion failed: {e}", file=sys.stderr)
        sys.exit(1)
