"""Check Hindsight and Groq connections independently.

Run: python check_connections.py
Expected output: OK for both services. Any FAIL must be fixed before continuing.
"""

from __future__ import annotations

import sys

from dotenv import load_dotenv

from agent import check_groq_connection
from memory import check_hindsight_connection

load_dotenv()


def main() -> int:
    results = [
        ("Hindsight", check_hindsight_connection()),
        ("Groq", check_groq_connection()),
    ]
    failed = False
    for name, (ok, message) in results:
        label = "OK" if ok else "FAIL"
        print(f"{name}: {label} - {message}")
        if not ok:
            failed = True
    if failed:
        print("\nOne or more connections failed. Check your .env configuration and network.")
        return 1
    print("\nAll connections OK.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
