"""End-to-end memory loop check: retain an incident, then recall it with
different wording. Prints PASS or FAIL.

Run: python test_memory.py
"""

from __future__ import annotations

import sys
import uuid

from dotenv import load_dotenv

from memory import (
    get_memory_status,
    recall_incidents,
    remember_resolution,
    verify_recalled,
)

load_dotenv()


def _contains_marker(results: list[dict], marker: str) -> bool:
    marker_lower = marker.lower()
    for item in results:
        haystack = " ".join(
            [
                str(item.get("text") or ""),
                str(item.get("context") or ""),
                str(item.get("metadata") or ""),
            ]
        ).lower()
        if marker_lower in haystack:
            return True
    return False


def main() -> int:
    status = get_memory_status()
    if not status["connected"]:
        print(f"FAIL: {status['error']}")
        return 1

    marker = uuid.uuid4().hex[:8]
    description = (
        "Checkout service requests intermittently fail with 503 errors while "
        "waiting for an exhausted database connection pool during traffic spikes "
        f"(test marker {marker})."
    )
    root_cause = f"Connection pool exhaustion (test marker {marker})."
    resolution = (
        "Corrected connection pool configuration and added pool saturation "
        f"monitoring (test marker {marker})."
    )

    retained = remember_resolution(
        description=description,
        root_cause=root_cause,
        resolution=resolution,
        incident_id=f"TEST-{marker}",
    )
    if not retained["ok"]:
        print(f"FAIL: retain failed: {retained['error']}")
        return 1
    print(f"Retained test incident: items_count={retained['items_count']}")

    verification_query = (
        "Users report API 503 failures from database connection exhaustion "
        f"during load spikes (verification {marker})."
    )
    verification = verify_recalled(
        query=verification_query,
        expected_text=marker,
        max_attempts=6,
        delay_seconds=2.0,
    )
    if not verification["ok"]:
        print(f"FAIL: recall verification failed: {verification['error']}")
        return 1
    print(f"Recall verification: {verification['status']}")
    if not verification["searchable"]:
        print(
            "FAIL: retained memory was not searchable yet after polling. "
            "Try again in a few seconds."
        )
        return 1

    different_query = (
        "Payment API is failing under traffic spikes because database "
        "connections are timing out and the pool is exhausted."
    )
    recalled = recall_incidents(different_query, limit=5)
    if not recalled["ok"]:
        print(f"FAIL: recall failed: {recalled['error']}")
        return 1
    if not recalled["results"]:
        print("FAIL: recall returned no results for the retained incident.")
        return 1
    if not _contains_marker(recalled["results"], marker):
        print(
            "FAIL: recall returned results, but the newly retained test "
            "incident was not among them."
        )
        for index, item in enumerate(recalled["results"], 1):
            snippet = str(item.get("text") or "").replace("\n", " ")[:120]
            print(f"  {index}. {snippet}")
        return 1

    print(f"Recalled {recalled['count']} result(s) using different wording.")
    print("PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
