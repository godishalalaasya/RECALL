"""Compare RECALL investigation with and without Hindsight memory in the terminal.

Run: python test_agent.py
"""

from __future__ import annotations

import sys
from typing import Any

from dotenv import load_dotenv

from agent import investigate_incident
from memory import (
    get_memory_status,
    load_sample_incidents,
    remember_resolution,
    verify_recalled,
)

load_dotenv()

SAMPLE_INCIDENT_QUERY = (
    "Our API is intermittently failing because database connections are timing out."
)


def _print_list(items: list[Any], empty_message: str) -> None:
    if not items:
        print(f"  - {empty_message}")
        return
    for item in items:
        if isinstance(item, dict):
            if "fact" in item:
                ref = item.get("ref") or item.get("memory_id") or "?"
                print(f"  - [{ref}] {item.get('fact')}")
            elif "cause" in item:
                label = (
                    "HISTORICAL EVIDENCE"
                    if item.get("evidence_type") == "historical_evidence"
                    else "HYPOTHESIS"
                )
                reasoning = item.get("reasoning") or ""
                suffix = f" — {reasoning}" if reasoning else ""
                print(f"  - ({label}) {item.get('cause')}{suffix}")
            elif "title" in item:
                why = item.get("why_relevant") or ""
                suffix = f" — {why}" if why else ""
                ref = item.get("ref") or item.get("memory_id") or ""
                print(f"  - [{ref}] {item.get('title')}{suffix}")
            else:
                print(f"  - {item}")
        else:
            print(f"  - {item}")


def _print_report(title: str, result: dict[str, Any]) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)
    if not result["ok"]:
        print(f"ERROR: {result['error']}")
        return
    report = result["report"]
    print(f"Memory used: {'yes' if result['memory_used'] else 'no'}"
          f" ({len(result['memories'])} retrieved)")
    if result.get("memory_error"):
        print(f"Memory error: {result['memory_error']}")
    print(f"\nSummary:\n  {report['summary']}")
    print("\nHistorical evidence (from Hindsight only):")
    _print_list(
        report["historical_evidence"],
        "No historical evidence available.",
    )
    print("\nSimilar incidents (from Hindsight only):")
    _print_list(report["similar_incidents"], "No similar past incidents found.")
    print("\nPossible causes:")
    _print_list(report["possible_causes"], "No possible causes returned.")
    print("\nHypotheses / open questions:")
    _print_list(report["hypotheses"], "None listed.")
    print("\nRecommended investigation steps:")
    _print_list(report["recommended_steps"], "No steps returned.")
    confidence = report["confidence"]
    print(f"\nConfidence: {confidence['level']}")
    if confidence.get("reason"):
        print(f"  {confidence['reason']}")


def _ensure_demo_memory() -> None:
    status = get_memory_status()
    if not status["connected"]:
        print(f"WARNING: Hindsight is not available: {status['error']}")
        return
    if (status.get("memory_count") or 0) > 0:
        return
    samples = load_sample_incidents()
    if not samples:
        return
    first = samples[0]
    description = f"{first['title']}: {first['symptoms']}"
    print("Memory bank is empty; seeding INC-101 from sample incident data...")
    retained = remember_resolution(
        description=description,
        root_cause=first["root_cause"],
        resolution=first["resolution"],
        incident_id=first["id"],
    )
    if not retained["ok"]:
        print(f"WARNING: could not seed demo memory: {retained['error']}")
        return
    verification = verify_recalled(
        query=description,
        expected_text=first["root_cause"],
        max_attempts=5,
        delay_seconds=2.0,
    )
    if verification["ok"]:
        print(f"Seed verification: {verification['status']}")
    else:
        print(f"WARNING: seed verification failed: {verification['error']}")


def main() -> int:
    _ensure_demo_memory()

    print(f"Incident: {SAMPLE_INCIDENT_QUERY}")
    baseline = investigate_incident(SAMPLE_INCIDENT_QUERY, use_memory=False)
    with_memory = investigate_incident(SAMPLE_INCIDENT_QUERY, use_memory=True)

    _print_report("NO-MEMORY BASELINE (Hindsight skipped)", baseline)
    _print_report("WITH HINDSIGHT MEMORY", with_memory)

    if not baseline["ok"] or not with_memory["ok"]:
        print("\nFAIL: one or both investigations failed.")
        return 1
    if not with_memory["memory_used"]:
        print(
            "\nFAIL: the memory-enabled run did not use any recalled memory. "
            "Run test_memory.py or seed demo memories first."
        )
        return 1
    print("\nPASS: both investigations completed; memory-enabled run used recalled history.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
