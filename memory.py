"""Hindsight memory layer for RECALL.

All calls to Hindsight are wrapped here so that failures surface as short,
readable messages instead of raw stack traces. No API key is ever logged or
returned in an error string.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from hindsight_client import Hindsight

load_dotenv()

DEFAULT_BANK_ID = "recall-project-incidents"
DEFAULT_VERIFY_ATTEMPTS = 5
DEFAULT_VERIFY_DELAY_SECONDS = 2.0
RECALL_MEMORY_TAG = "recall-incident-resolution"
DATA_DIR = Path(__file__).with_name("data")
SAMPLE_INCIDENTS_PATH = DATA_DIR / "sample_incidents.json"

_STOPWORDS = {
    "about",
    "after",
    "again",
    "also",
    "been",
    "before",
    "being",
    "between",
    "could",
    "from",
    "have",
    "into",
    "more",
    "most",
    "other",
    "over",
    "same",
    "should",
    "some",
    "such",
    "than",
    "that",
    "their",
    "them",
    "then",
    "there",
    "these",
    "they",
    "this",
    "those",
    "through",
    "under",
    "until",
    "very",
    "were",
    "what",
    "when",
    "where",
    "which",
    "while",
    "with",
    "would",
    "your",
}


class MemoryConfigError(RuntimeError):
    """Raised when required Hindsight configuration is missing."""


class MemoryServiceError(RuntimeError):
    """Raised when a Hindsight request fails."""


def _check_configured() -> bool:
    return bool(
        os.getenv("HINDSIGHT_API_KEY", "").strip()
        and os.getenv("HINDSIGHT_BASE_URL", "").strip()
    )


def get_bank_id() -> str:
    return os.getenv("HINDSIGHT_BANK_ID", "").strip() or DEFAULT_BANK_ID


def _sanitize(text: str) -> str:
    key = os.getenv("HINDSIGHT_API_KEY", "").strip()
    if key:
        text = text.replace(key, "[redacted]")
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 260:
        text = text[:257] + "..."
    return text


def _status_code(exc: BaseException) -> int | None:
    for attr in ("status", "status_code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    if response is not None:
        for attr in ("status", "status_code"):
            value = getattr(response, attr, None)
            if isinstance(value, int):
                return value
    return None


def _detail_from_exception(exc: BaseException) -> str:
    body: Any = getattr(exc, "body", None)
    if body is None:
        body = getattr(exc, "data", None)
    if isinstance(body, bytes):
        body = body.decode("utf-8", errors="replace")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except (TypeError, ValueError):
            pass
    if isinstance(body, dict):
        for key in ("detail", "message", "error", "reason"):
            value = body.get(key)
            if isinstance(value, dict):
                value = value.get("message") or value.get("detail")
            if value:
                return _sanitize(str(value))
    if isinstance(body, str) and body.strip():
        return _sanitize(body)
    reason = getattr(exc, "reason", None)
    if reason:
        return _sanitize(str(reason))
    return _sanitize(str(exc) or exc.__class__.__name__)


def _readable_error(exc: BaseException) -> str:
    status = _status_code(exc)
    detail = _detail_from_exception(exc)

    if status == 401:
        return (
            "Hindsight authentication failed (HTTP 401). "
            "Check HINDSIGHT_API_KEY in .env."
        )
    if status == 403:
        return (
            "Hindsight denied access (HTTP 403). "
            "Check that HINDSIGHT_API_KEY can access this bank."
        )
    if status == 404:
        return f"Hindsight resource was not found (HTTP 404): {detail}"
    if status == 422:
        return f"Hindsight rejected the request (HTTP 422): {detail}"
    if status == 429:
        return "Hindsight is rate limiting requests (HTTP 429). Try again shortly."
    if status is not None and 500 <= status <= 599:
        return f"Hindsight is temporarily unavailable (HTTP {status}). Try again shortly."
    if "timed out" in detail.lower() or "timeout" in detail.lower():
        return "Hindsight request timed out. Check HINDSIGHT_BASE_URL and connectivity."

    base = "Hindsight request failed"
    if status is not None:
        base += f" (HTTP {status})"
    return f"{base}: {detail}" if detail else base


def _is_not_found(exc: BaseException) -> bool:
    return _status_code(exc) == 404


def get_client() -> Hindsight:
    if not _check_configured():
        raise MemoryConfigError(
            "Hindsight is not configured. Set HINDSIGHT_API_KEY and "
            "HINDSIGHT_BASE_URL in .env."
        )
    try:
        timeout = float(os.getenv("HINDSIGHT_TIMEOUT_SECONDS", "60") or "60")
    except ValueError:
        timeout = 60.0
    client = Hindsight(
        base_url=os.getenv("HINDSIGHT_BASE_URL", "").strip(),
        api_key=os.getenv("HINDSIGHT_API_KEY", "").strip(),
        timeout=timeout,
    )
    return client


def _close_client(client: Any) -> None:
    try:
        client.close()
    except Exception:
        pass


def ensure_bank(client: Any | None = None, bank_id: str | None = None) -> None:
    """Create the configured Hindsight bank if it does not already exist.

    ``Hindsight.create_bank`` is an idempotent create-or-update call. Passing
    only the bank id makes it create a default bank without overwriting any
    existing configuration.
    """
    bank = bank_id or get_bank_id()
    owns_client = client is None
    if client is None:
        client = get_client()
    try:
        client.create_bank(bank_id=bank)
    except MemoryConfigError:
        raise
    except Exception as exc:
        raise MemoryServiceError(_readable_error(exc)) from exc
    finally:
        if owns_client:
            _close_client(client)


def _get_field(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _safe_scores(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "to_dict"):
        try:
            return value.to_dict()
        except Exception:
            return {}
    return {}


def _serialize_result(result: Any, rank: int) -> dict[str, Any]:
    scores = _safe_scores(_get_field(result, "scores"))
    final_score = scores.get("final") if isinstance(scores, dict) else None
    if final_score is None and isinstance(scores, dict):
        final_score = scores.get("reranker") or scores.get("semantic")
    metadata = _get_field(result, "metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    tags = _get_field(result, "tags")
    if tags is None:
        tags = []
    return {
        "id": str(_get_field(result, "id", "") or ""),
        "text": str(_get_field(result, "text", "") or "").strip(),
        "type": str(_get_field(result, "type", "") or "experience"),
        "context": _get_field(result, "context"),
        "metadata": metadata,
        "tags": list(tags),
        "mentioned_at": _get_field(result, "mentioned_at"),
        "document_id": _get_field(result, "document_id"),
        "score": final_score,
        "rank": rank,
    }


def _extract_results(response: Any, limit: int = 5) -> list[dict[str, Any]]:
    raw_results = _get_field(response, "results", None)
    if raw_results is None and isinstance(response, list):
        raw_results = response
    if not raw_results:
        return []

    serialized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_results:
        candidate = _serialize_result(item, len(serialized) + 1)
        if not candidate["text"]:
            continue
        dedupe_key = candidate["id"] or candidate["text"]
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        serialized.append(candidate)
        if len(serialized) >= max(1, limit):
            break
    return serialized


def _recall_with_client(
    client: Any,
    bank_id: str,
    description: str,
    limit: int,
) -> list[dict[str, Any]]:
    budget = os.getenv("HINDSIGHT_RECALL_BUDGET", "").strip() or "mid"
    try:
        response = client.recall(
            bank_id=bank_id,
            query=description,
            budget=budget,
            max_tokens=4096,
        )
    except Exception as exc:
        if _is_not_found(exc):
            # RECALL creates the bank on first use so recall on a fresh bank is
            # an honest empty result rather than a failure.
            try:
                client.create_bank(bank_id=bank_id)
            except Exception as create_exc:
                raise MemoryServiceError(_readable_error(create_exc)) from create_exc
            return []
        raise MemoryServiceError(_readable_error(exc)) from exc
    return _extract_results(response, limit=limit)


def recall_incidents(
    description: str,
    bank_id: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Query Hindsight for previous incidents similar to ``description``.

    Always returns a dictionary so callers can display errors cleanly:
    ``{"ok", "results", "count", "bank_id", "error"}``.
    """
    bank = bank_id or get_bank_id()
    query = (description or "").strip()
    if not query:
        return {
            "ok": False,
            "results": [],
            "count": 0,
            "bank_id": bank,
            "error": "Cannot recall memories for an empty incident description.",
        }

    client = None
    try:
        client = get_client()
        results = _recall_with_client(client, bank, query, limit=limit)
        return {
            "ok": True,
            "results": results,
            "count": len(results),
            "bank_id": bank,
            "error": None,
        }
    except MemoryConfigError as exc:
        return {
            "ok": False,
            "results": [],
            "count": 0,
            "bank_id": bank,
            "error": str(exc),
        }
    except MemoryServiceError as exc:
        return {
            "ok": False,
            "results": [],
            "count": 0,
            "bank_id": bank,
            "error": str(exc),
        }
    except Exception as exc:  # pragma: no cover - defensive catch-all
        return {
            "ok": False,
            "results": [],
            "count": 0,
            "bank_id": bank,
            "error": _readable_error(exc),
        }
    finally:
        if client is not None:
            _close_client(client)


def format_resolution_memory(
    description: str,
    root_cause: str,
    resolution: str,
    incident_id: str | None = None,
) -> str:
    lines = []
    if incident_id:
        lines.append(f"Incident ID: {incident_id.strip()}")
    lines.extend(
        [
            f"Incident: {description.strip()}",
            f"Confirmed root cause: {root_cause.strip()}",
            f"Confirmed resolution: {resolution.strip()}",
        ]
    )
    return "\n".join(lines)


def remember_resolution(
    description: str,
    root_cause: str,
    resolution: str,
    incident_id: str | None = None,
    bank_id: str | None = None,
) -> dict[str, Any]:
    """Retain an engineer-confirmed incident resolution in Hindsight."""
    bank = bank_id or get_bank_id()
    description = (description or "").strip()
    root_cause = (root_cause or "").strip()
    resolution = (resolution or "").strip()
    incident_id = (incident_id or "").strip() or None

    missing = []
    if not description:
        missing.append("incident description")
    if not root_cause:
        missing.append("confirmed root cause")
    if not resolution:
        missing.append("confirmed resolution")
    if missing:
        return {
            "ok": False,
            "success": False,
            "items_count": 0,
            "bank_id": bank,
            "content": "",
            "error": "Missing required field(s): " + ", ".join(missing) + ".",
        }

    content = format_resolution_memory(
        description, root_cause, resolution, incident_id=incident_id
    )
    metadata: dict[str, str] = {
        "kind": "confirmed_resolution",
        "root_cause": root_cause,
        "resolution": resolution,
    }
    if incident_id:
        metadata["incident_id"] = incident_id

    client = None
    try:
        client = get_client()
        ensure_bank(client, bank)
        response = client.retain(
            bank_id=bank,
            content=content,
            context="Confirmed incident root cause and resolution saved by RECALL.",
            document_id=incident_id,
            metadata=metadata,
            tags=[RECALL_MEMORY_TAG],
        )
        success_raw = _get_field(response, "success", True)
        success = bool(success_raw) if success_raw is not None else True
        items_count_raw = _get_field(response, "items_count", 0)
        try:
            items_count = int(items_count_raw or 0)
        except (TypeError, ValueError):
            items_count = 0
        if not success:
            return {
                "ok": False,
                "success": False,
                "items_count": items_count,
                "bank_id": bank,
                "content": content,
                "error": "Hindsight did not confirm that the memory was retained.",
            }
        return {
            "ok": True,
            "success": True,
            "items_count": items_count,
            "bank_id": bank,
            "content": content,
            "error": None,
        }
    except MemoryConfigError as exc:
        return {
            "ok": False,
            "success": False,
            "items_count": 0,
            "bank_id": bank,
            "content": content,
            "error": str(exc),
        }
    except Exception as exc:
        message = (
            str(exc)
            if isinstance(exc, MemoryServiceError)
            else _readable_error(exc)
        )
        return {
            "ok": False,
            "success": False,
            "items_count": 0,
            "bank_id": bank,
            "content": content,
            "error": message,
        }
    finally:
        if client is not None:
            _close_client(client)


def _text_matches_expected(results: list[dict[str, Any]], expected_text: str | None) -> bool:
    if not results:
        return False
    if not expected_text or not expected_text.strip():
        return True

    combined_parts = []
    for item in results:
        combined_parts.append(str(item.get("text") or ""))
        combined_parts.append(str(item.get("context") or ""))
        metadata = item.get("metadata") or {}
        if isinstance(metadata, dict):
            combined_parts.extend(str(v) for v in metadata.values())
    combined = " ".join(combined_parts).lower()
    expected = expected_text.strip().lower()
    if expected in combined:
        return True

    words = [
        word
        for word in re.findall(r"[a-z0-9][a-z0-9_\-]{2,}", expected)
        if word not in _STOPWORDS
    ]
    unique_words = list(dict.fromkeys(words))
    if not unique_words:
        return True
    hits = sum(1 for word in unique_words if word in combined)
    needed = 1 if len(unique_words) == 1 else max(2, math.ceil(len(unique_words) * 0.5))
    return hits >= needed


def verify_recalled(
    query: str,
    expected_text: str | None = None,
    bank_id: str | None = None,
    max_attempts: int | None = None,
    delay_seconds: float | None = None,
) -> dict[str, Any]:
    """Poll recall until a retained memory is searchable (or retries run out).

    Hindsight may process retained content asynchronously, so a successful
    retain does not guarantee immediate recall. Returns a ``status`` of
    ``"Searchable"`` or ``"Saved, still being processed"``.
    """
    bank = bank_id or get_bank_id()
    if max_attempts is None:
        try:
            max_attempts = int(
                os.getenv("HINDSIGHT_VERIFY_ATTEMPTS", str(DEFAULT_VERIFY_ATTEMPTS))
            )
        except ValueError:
            max_attempts = DEFAULT_VERIFY_ATTEMPTS
    if delay_seconds is None:
        try:
            delay_seconds = float(
                os.getenv(
                    "HINDSIGHT_VERIFY_DELAY_SECONDS",
                    str(DEFAULT_VERIFY_DELAY_SECONDS),
                )
            )
        except ValueError:
            delay_seconds = DEFAULT_VERIFY_DELAY_SECONDS
    attempts = max(1, max_attempts)
    delay = max(0.0, delay_seconds)

    last_error: str | None = None
    last_results: list[dict[str, Any]] = []
    for attempt in range(1, attempts + 1):
        result = recall_incidents(query, bank_id=bank, limit=5)
        if result["ok"]:
            last_error = None
            last_results = result["results"]
            if _text_matches_expected(last_results, expected_text):
                return {
                    "ok": True,
                    "searchable": True,
                    "status": "Searchable",
                    "attempts": attempt,
                    "results": last_results,
                    "bank_id": bank,
                    "error": None,
                }
        else:
            last_error = result["error"]
        if attempt < attempts and delay > 0:
            time.sleep(delay)

    if last_error and not last_results:
        return {
            "ok": False,
            "searchable": False,
            "status": "Verification failed",
            "attempts": attempts,
            "results": [],
            "bank_id": bank,
            "error": last_error,
        }
    return {
        "ok": True,
        "searchable": False,
        "status": "Saved, still being processed",
        "attempts": attempts,
        "results": last_results,
        "bank_id": bank,
        "error": None,
    }


def get_memory_status() -> dict[str, Any]:
    """Return live Hindsight connectivity status and memory count.

    Nothing here is hardcoded: the status and count come from live API calls.
    """
    bank = get_bank_id()
    if not _check_configured():
        return {
            "ok": False,
            "connected": False,
            "status": "Not configured",
            "bank_id": bank,
            "memory_count": None,
            "api_version": None,
            "error": (
                "Hindsight is not configured. Set HINDSIGHT_API_KEY and "
                "HINDSIGHT_BASE_URL in .env."
            ),
        }

    client = None
    try:
        client = get_client()
        version_info = client.get_version()
        api_version = _get_field(version_info, "api_version", None)
        try:
            listing = client.list_memories(bank_id=bank, limit=1)
            memory_count = int(_get_field(listing, "total", 0) or 0)
        except Exception as exc:
            if _is_not_found(exc):
                try:
                    client.create_bank(bank_id=bank)
                except Exception as create_exc:
                    raise MemoryServiceError(_readable_error(create_exc)) from create_exc
                memory_count = 0
            else:
                raise MemoryServiceError(_readable_error(exc)) from exc
        return {
            "ok": True,
            "connected": True,
            "status": "Connected",
            "bank_id": bank,
            "memory_count": memory_count,
            "api_version": api_version,
            "error": None,
        }
    except MemoryConfigError as exc:
        return {
            "ok": False,
            "connected": False,
            "status": "Not configured",
            "bank_id": bank,
            "memory_count": None,
            "api_version": None,
            "error": str(exc),
        }
    except Exception as exc:
        message = (
            str(exc)
            if isinstance(exc, MemoryServiceError)
            else _readable_error(exc)
        )
        return {
            "ok": False,
            "connected": False,
            "status": "Unavailable",
            "bank_id": bank,
            "memory_count": None,
            "api_version": None,
            "error": message,
        }
    finally:
        if client is not None:
            _close_client(client)


def check_hindsight_connection() -> tuple[bool, str]:
    """Test the Hindsight API connection independently. Never raises."""
    if not _check_configured():
        return (
            False,
            "Hindsight is not configured. Set HINDSIGHT_API_KEY and "
            "HINDSIGHT_BASE_URL in .env.",
        )
    client = None
    try:
        client = get_client()
        version_info = client.get_version()
        api_version = _get_field(version_info, "api_version", None)
        if api_version:
            return (
                True,
                f"Hindsight API reachable (version {api_version}, bank '{get_bank_id()}').",
            )
        return True, f"Hindsight API reachable (bank '{get_bank_id()}')."
    except MemoryConfigError as exc:
        return False, str(exc)
    except Exception as exc:
        message = (
            str(exc)
            if isinstance(exc, MemoryServiceError)
            else _readable_error(exc)
        )
        return False, message
    finally:
        if client is not None:
            _close_client(client)


def load_sample_incidents() -> list[dict[str, Any]]:
    """Load the synthetic sample incidents used by the demo UI and scripts."""
    try:
        raw = json.loads(SAMPLE_INCIDENTS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    incidents: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            incidents.append(item)
    return incidents


def seed_demo_memories(
    incidents: list[dict[str, Any]] | None = None,
    verify: bool = True,
    bank_id: str | None = None,
) -> list[dict[str, Any]]:
    """Retain all synthetic sample incidents and optionally verify recall."""
    items = incidents if incidents is not None else load_sample_incidents()
    results: list[dict[str, Any]] = []
    for item in items:
        incident_id = str(item.get("id") or "").strip() or None
        title = str(item.get("title") or "").strip()
        symptoms = str(item.get("symptoms") or item.get("description") or "").strip()
        description = f"{title}: {symptoms}" if title else symptoms
        root_cause = str(item.get("root_cause") or "").strip()
        resolution = str(item.get("resolution") or "").strip()
        remember = remember_resolution(
            description=description,
            root_cause=root_cause,
            resolution=resolution,
            incident_id=incident_id,
            bank_id=bank_id,
        )
        entry: dict[str, Any] = {
            "id": incident_id or title or "incident",
            "title": title,
            "description": description,
            "root_cause": root_cause,
            "resolution": resolution,
            "ok": remember["ok"],
            "error": remember["error"],
            "items_count": remember["items_count"],
            "status": "Saved",
        }
        if remember["ok"] and verify:
            verification = verify_recalled(
                query=description,
                expected_text=f"{root_cause} {resolution}",
                bank_id=bank_id,
                max_attempts=3,
                delay_seconds=1.0,
            )
            entry["status"] = verification["status"]
            if not verification["ok"]:
                entry["error"] = verification["error"]
        results.append(entry)
    return results
