"""Incident investigation agent: Hindsight recall + Groq reasoning."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from dotenv import load_dotenv
from groq import BadRequestError, Groq

from memory import recall_incidents
from prompts import (
    EMPTY_MEMORY_NOTE,
    MEMORY_ERROR_NOTE,
    NO_MEMORY_NOTE,
    SYSTEM_PROMPT,
)

load_dotenv()

DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
DEFAULT_MAX_LOG_CHARS = 12000

_WORD_RE = re.compile(r"[a-z0-9][a-z0-9_\-]{2,}")
_SMALL_WORDS = {
    "about",
    "after",
    "again",
    "also",
    "and",
    "are",
    "because",
    "been",
    "before",
    "being",
    "between",
    "but",
    "can",
    "could",
    "did",
    "does",
    "from",
    "had",
    "has",
    "have",
    "into",
    "its",
    "more",
    "not",
    "our",
    "over",
    "should",
    "some",
    "such",
    "than",
    "that",
    "the",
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
    "was",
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


def _max_log_chars() -> int:
    try:
        value = int(os.getenv("RECALL_MAX_LOG_CHARS", str(DEFAULT_MAX_LOG_CHARS)))
        return max(200, value)
    except ValueError:
        return DEFAULT_MAX_LOG_CHARS


def truncate_log(text: str, max_chars: int | None = None) -> str:
    """Keep the head and tail of a long log so very large inputs stay usable."""
    raw = str(text or "")
    limit = max_chars if max_chars is not None else _max_log_chars()
    if len(raw) <= limit:
        return raw

    marker = (
        f"\n\n... [truncated {len(raw) - limit} characters; "
        "kept head and tail] ...\n\n"
    )
    budget = limit - len(marker)
    if budget < 2:
        return raw[:limit]
    head_len = budget // 2
    tail_len = budget - head_len
    return raw[:head_len] + marker + raw[-tail_len:]


def get_groq_model() -> str:
    return os.getenv("GROQ_MODEL", "").strip() or DEFAULT_GROQ_MODEL


def _groq_api_key() -> str:
    return os.getenv("GROQ_API_KEY", "").strip()


def _sanitize_groq(text: str) -> str:
    key = _groq_api_key()
    if key:
        text = text.replace(key, "[redacted]")
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 260:
        text = text[:257] + "..."
    return text


def _groq_status(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    if response is not None:
        for attr in ("status_code", "status"):
            value = getattr(response, attr, None)
            if isinstance(value, int):
                return value
    return None


def _groq_detail(exc: BaseException) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        for key in ("message", "detail", "error"):
            value = body.get(key)
            if isinstance(value, dict):
                value = value.get("message") or value.get("detail")
            if value:
                return _sanitize_groq(str(value))
    if isinstance(body, str) and body.strip():
        return _sanitize_groq(body)
    message = getattr(exc, "message", None)
    if message:
        return _sanitize_groq(str(message))
    return _sanitize_groq(str(exc) or exc.__class__.__name__)


def _readable_groq_error(exc: BaseException) -> str:
    status = _groq_status(exc)
    detail = _groq_detail(exc)
    name = exc.__class__.__name__

    if status == 401 or name == "AuthenticationError":
        return (
            "Groq authentication failed (HTTP 401). "
            "Check GROQ_API_KEY in .env."
        )
    if status == 403 or name == "PermissionDeniedError":
        return (
            "Groq denied access (HTTP 403). Check the GROQ_API_KEY permissions."
        )
    if status == 404 or name == "NotFoundError":
        return (
            f"Groq could not find the requested model (HTTP 404). "
            f"Check GROQ_MODEL in .env ({detail})."
        )
    if status == 429 or name == "RateLimitError":
        return "Groq rate limit reached (HTTP 429). Wait and try again."
    if status == 400 or name == "BadRequestError":
        lowered = detail.lower()
        if "model" in lowered and ("decommission" in lowered or "not found" in lowered or "does not exist" in lowered):
            return (
                f"Groq rejected the configured model. Check GROQ_MODEL in .env ({detail})."
            )
        return f"Groq rejected the request (HTTP 400): {detail}"
    if name in ("APITimeoutError",) or "timed out" in detail.lower():
        return "Groq request timed out. Try again shortly."
    if name in ("APIConnectionError",) or "connection" in detail.lower():
        return "Could not connect to Groq. Check network connectivity and try again."
    if status is not None and 500 <= status <= 599:
        return f"Groq is temporarily unavailable (HTTP {status}). Try again shortly."
    base = "Groq request failed"
    if status is not None:
        base += f" (HTTP {status})"
    return f"{base}: {detail}" if detail else base


def check_groq_connection() -> tuple[bool, str]:
    """Test the Groq API connection and configured model independently."""
    key = _groq_api_key()
    if not key:
        return False, "Groq is not configured. Set GROQ_API_KEY in .env."
    client = None
    try:
        client = Groq(api_key=key)
        response = client.models.list()
        models = getattr(response, "data", None) or []
        model_ids: list[str] = []
        for item in models:
            if isinstance(item, dict):
                model_id = item.get("id")
            else:
                model_id = getattr(item, "id", None)
            if model_id:
                model_ids.append(str(model_id))
        model = get_groq_model()
        if model_ids and model not in model_ids:
            return (
                False,
                f"Groq API reachable, but GROQ_MODEL '{model}' is not in the "
                "available model list. Update GROQ_MODEL in .env.",
            )
        return True, f"Groq API reachable (model {model})."
    except Exception as exc:
        return False, _readable_groq_error(exc)
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def _format_memories_for_prompt(memories: list[dict[str, Any]]) -> str:
    if not memories:
        return "NONE — no relevant past incidents were retrieved."
    blocks: list[str] = []
    for index, memory in enumerate(memories, 1):
        ref = f"M{index}"
        lines = [f"[{ref}] Hindsight id: {memory.get('id') or 'unknown'}"]
        memory_type = memory.get("type")
        if memory_type:
            lines.append(f"Memory type: {memory_type}")
        if memory.get("mentioned_at"):
            lines.append(f"Mentioned at: {memory.get('mentioned_at')}")
        if memory.get("tags"):
            lines.append(f"Tags: {', '.join(str(t) for t in memory.get('tags') or [])}")
        lines.append("Memory text:")
        lines.append(str(memory.get("text") or "").strip())
        if memory.get("context"):
            lines.append(f"Context: {memory.get('context')}")
        blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks)


def _build_user_prompt(
    description: str,
    memories: list[dict[str, Any]],
    use_memory: bool,
    memory_error: str | None,
) -> str:
    if not use_memory:
        memory_note = NO_MEMORY_NOTE
        memory_mode = "DISABLED (no-memory baseline)"
        recall_status = "Not queried — memory disabled for this run."
    elif memory_error:
        memory_note = MEMORY_ERROR_NOTE
        memory_mode = "ENABLED (recall unavailable)"
        recall_status = "Recall failed; no historical memory is available."
    elif not memories:
        memory_note = EMPTY_MEMORY_NOTE
        memory_mode = "ENABLED (no relevant memories found)"
        recall_status = "Recall succeeded but returned 0 relevant memories."
    else:
        memory_note = (
            "Use only the retrieved memories below as historical evidence. Cite "
            "their references (M1, M2, ...) in historical_evidence, similar_incidents, "
            "and any evidence-backed possible cause."
        )
        memory_mode = "ENABLED"
        recall_status = f"Recall returned {len(memories)} relevant memor{'y' if len(memories) == 1 else 'ies'}."

    return f"""\
MEMORY MODE: {memory_mode}
HINDSIGHT RECALL STATUS: {recall_status}

CURRENT INCIDENT (submitted by an engineer):
<<<INCIDENT_START>>>
{description}
<<<INCIDENT_END>>>

RETRIEVED PAST EXPERIENCE FROM HINDSIGHT:
<<<MEMORY_START>>>
{_format_memories_for_prompt(memories)}
<<<MEMORY_END>>>

INSTRUCTIONS FOR THIS RUN:
{memory_note}

Return only the JSON object described in the system prompt."""


def _parse_json_object(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("The model returned an empty response.")
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except ValueError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("The model response was not valid JSON.")
        try:
            parsed = json.loads(text[start : end + 1])
        except ValueError as exc:
            raise ValueError("The model response was not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ValueError("The model response was JSON but not an object.")
    return parsed


def _listify(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, dict):
        for key in (
            "text",
            "fact",
            "evidence",
            "description",
            "cause",
            "title",
            "step",
            "action",
            "message",
            "summary",
        ):
            if key in value:
                cleaned = _clean_text(value[key])
                if cleaned:
                    return cleaned
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        parts = [_clean_text(item) for item in value]
        return "; ".join(part for part in parts if part)
    return str(value).strip()


def _memory_lookup(
    memories: list[dict[str, Any]],
) -> tuple[dict[str, tuple[str, dict[str, Any]]], dict[str, tuple[str, dict[str, Any]]]]:
    by_ref: dict[str, tuple[str, dict[str, Any]]] = {}
    by_id: dict[str, tuple[str, dict[str, Any]]] = {}
    for index, memory in enumerate(memories, 1):
        ref = f"M{index}"
        entry = (ref, memory)
        by_ref[ref.lower()] = entry
        memory_id = str(memory.get("id") or "").strip()
        if memory_id:
            by_id[memory_id.lower()] = entry
    return by_ref, by_id


def _resolve_memory_ref(
    value: Any,
    lookup: tuple[dict[str, tuple[str, dict[str, Any]]], dict[str, tuple[str, dict[str, Any]]]],
) -> tuple[str, dict[str, Any]] | None:
    by_ref, by_id = lookup
    if value is None:
        return None
    if isinstance(value, int):
        candidate = f"m{value}"
        if candidate in by_ref:
            return by_ref[candidate]
        return None
    text = _clean_text(value).strip().lower()
    if not text:
        return None
    if text in by_ref:
        return by_ref[text]
    if text in by_id:
        return by_id[text]
    for token in re.findall(r"m\d+", text):
        if token in by_ref:
            return by_ref[token]
    for memory_id, entry in by_id.items():
        if text and (text == memory_id or text in memory_id):
            return entry
    return None


def _tokens(text: str) -> list[str]:
    words = _WORD_RE.findall(text.lower())
    return [word for word in dict.fromkeys(words) if word not in _SMALL_WORDS]


def _grounded_memory_for_text(
    text: str, memories: list[dict[str, Any]]
) -> tuple[str, dict[str, Any]] | None:
    if not text.strip() or not memories:
        return None
    lowered = text.lower().strip()
    tokens = _tokens(text)
    best: tuple[str, dict[str, Any]] | None = None
    best_hits = 0
    for index, memory in enumerate(memories, 1):
        blob = (
            f"{memory.get('text') or ''} {memory.get('context') or ''}"
        ).lower()
        if not blob:
            continue
        if len(lowered) >= 12 and lowered in blob:
            return (f"M{index}", memory)
        if not tokens:
            continue
        hits = sum(1 for token in tokens if token in blob)
        needed = 1 if len(tokens) == 1 else max(2, (len(tokens) + 1) // 2)
        if hits >= needed and hits > best_hits:
            best_hits = hits
            best = (f"M{index}", memory)
    return best


def _derive_title(memory_text: str, ref: str) -> str:
    first_line = (memory_text or "").strip().splitlines()[0] if memory_text.strip() else ""
    first_line = re.sub(r"^incident(?:\s+id)?\s*:?\s*", "", first_line, flags=re.IGNORECASE)
    first_line = first_line.strip(" -–—:")
    if len(first_line) > 80:
        first_line = first_line[:77] + "..."
    return first_line or f"Retrieved incident ({ref})"


def _normalize_evidence(
    raw_value: Any,
    memories: list[dict[str, Any]],
    memory_allowed: bool,
    lookup: tuple[dict[str, tuple[str, dict[str, Any]]], dict[str, tuple[str, dict[str, Any]]]],
) -> list[dict[str, Any]]:
    if not memory_allowed or not memories:
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in _listify(raw_value):
        ref_input = None
        if isinstance(item, dict):
            ref_input = (
                item.get("memory_id")
                or item.get("ref")
                or item.get("id")
                or item.get("memory")
            )
            fact = _clean_text(
                item.get("fact")
                or item.get("evidence")
                or item.get("text")
                or item.get("description")
                or item
            )
        else:
            fact = _clean_text(item)
        if not fact:
            continue
        match = _resolve_memory_ref(ref_input, lookup)
        if match is None:
            match = _grounded_memory_for_text(fact, memories)
        if match is None:
            # Never present ungrounded model text as historical evidence.
            continue
        ref, memory = match
        key = (ref, fact.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "memory_id": str(memory.get("id") or ""),
                "ref": ref,
                "fact": fact,
            }
        )
    return out


def _normalize_similar(
    raw_value: Any,
    memories: list[dict[str, Any]],
    memory_allowed: bool,
    lookup: tuple[dict[str, tuple[str, dict[str, Any]]], dict[str, tuple[str, dict[str, Any]]]],
) -> list[dict[str, Any]]:
    if not memory_allowed or not memories:
        return []
    out: list[dict[str, Any]] = []
    seen_refs: set[str] = set()
    for item in _listify(raw_value):
        ref_input = None
        if isinstance(item, dict):
            ref_input = (
                item.get("memory_id")
                or item.get("ref")
                or item.get("id")
                or item.get("memory")
            )
            title = _clean_text(
                item.get("title")
                or item.get("incident")
                or item.get("summary")
                or item.get("name")
                or ""
            )
            why = _clean_text(
                item.get("why_relevant")
                or item.get("relevance")
                or item.get("reason")
                or item.get("explanation")
                or ""
            )
            if not title and not why:
                continue
            text_guess = f"{title} {why}".strip()
        else:
            title = _clean_text(item)
            why = ""
            text_guess = title
        if not text_guess:
            continue
        match = _resolve_memory_ref(ref_input, lookup)
        if match is None:
            match = _grounded_memory_for_text(text_guess, memories)
        if match is None:
            # Do not allow invented historical incidents.
            continue
        ref, memory = match
        if ref in seen_refs:
            continue
        seen_refs.add(ref)
        if not title:
            title = _derive_title(str(memory.get("text") or ""), ref)
        out.append(
            {
                "memory_id": str(memory.get("id") or ""),
                "ref": ref,
                "title": title,
                "why_relevant": why,
            }
        )
    return out


def _normalize_causes(
    raw_value: Any,
    memories: list[dict[str, Any]],
    memory_allowed: bool,
    lookup: tuple[dict[str, tuple[str, dict[str, Any]]], dict[str, tuple[str, dict[str, Any]]]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in _listify(raw_value):
        ref_inputs: list[Any] = []
        raw_type = ""
        if isinstance(item, dict):
            cause = _clean_text(
                item.get("cause")
                or item.get("title")
                or item.get("name")
                or item.get("description")
                or ""
            )
            reasoning = _clean_text(
                item.get("reasoning")
                or item.get("explanation")
                or item.get("why")
                or item.get("evidence")
                or ""
            )
            raw_type = _clean_text(
                item.get("evidence_type")
                or item.get("basis")
                or item.get("kind")
                or item.get("type")
                or ""
            )
            ref_value = (
                item.get("memory_id")
                or item.get("memory_ids")
                or item.get("ref")
                or item.get("memory")
            )
            if ref_value is not None:
                ref_inputs = _listify(ref_value)
        else:
            cause = _clean_text(item)
            reasoning = ""
        if not cause:
            continue

        refs: list[str] = []
        is_evidence = False
        lowered_type = raw_type.lower()
        wants_evidence = any(
            marker in lowered_type
            for marker in ("historical", "evidence", "memory", "backed")
        )
        if memory_allowed and memories and wants_evidence:
            for ref_value in ref_inputs:
                match = _resolve_memory_ref(ref_value, lookup)
                if match is not None and match[0] not in refs:
                    refs.append(match[0])
            if not refs:
                grounded = _grounded_memory_for_text(f"{cause} {reasoning}", memories)
                if grounded is not None:
                    refs.append(grounded[0])
            if refs:
                is_evidence = True

        out.append(
            {
                "cause": cause,
                "evidence_type": "historical_evidence" if is_evidence else "hypothesis",
                "reasoning": reasoning,
                "memory_refs": refs,
            }
        )
    return out


def _normalize_steps(raw_value: Any) -> list[str]:
    steps: list[str] = []
    for item in _listify(raw_value):
        if isinstance(item, dict):
            text = _clean_text(
                item.get("step")
                or item.get("action")
                or item.get("description")
                or item.get("text")
                or item
            )
        else:
            text = _clean_text(item)
        if text:
            steps.append(text)
    return steps


def _normalize_confidence(raw_value: Any) -> dict[str, str]:
    if isinstance(raw_value, dict):
        level = _clean_text(
            raw_value.get("level")
            or raw_value.get("rating")
            or raw_value.get("label")
            or ""
        ).lower()
        reason = _clean_text(
            raw_value.get("reason")
            or raw_value.get("rationale")
            or raw_value.get("explanation")
            or ""
        )
        score = raw_value.get("score")
    else:
        level = _clean_text(raw_value).lower()
        reason = ""
        score = None

    if level not in ("low", "medium", "high"):
        if isinstance(score, (int, float)):
            if score >= 0.75:
                level = "high"
            elif score >= 0.45:
                level = "medium"
            else:
                level = "low"
        elif "high" in level:
            level = "high"
        elif "med" in level:
            level = "medium"
        elif "low" in level:
            level = "low"
        elif level:
            level = level[:24]
        else:
            level = "low"
    return {"level": level, "reason": reason}


def _normalize_report(
    data: dict[str, Any],
    memories: list[dict[str, Any]],
    memory_allowed: bool,
) -> dict[str, Any]:
    lookup = _memory_lookup(memories)
    summary = _clean_text(
        data.get("summary")
        or data.get("incident_summary")
        or data.get("overview")
        or ""
    )
    if not summary:
        summary = "No summary was returned by the model."

    raw_causes = (
        data.get("possible_causes")
        if "possible_causes" in data
        else data.get("causes")
    )
    possible_causes = _normalize_causes(
        raw_causes, memories, memory_allowed, lookup
    )

    raw_evidence = (
        data.get("historical_evidence")
        if "historical_evidence" in data
        else data.get("evidence")
    )
    historical_evidence = _normalize_evidence(
        raw_evidence, memories, memory_allowed, lookup
    )

    raw_hypotheses = data.get("hypotheses")
    hypotheses: list[str] = []
    for item in _listify(raw_hypotheses):
        text = _clean_text(item)
        if text:
            hypotheses.append(text)

    raw_similar = (
        data.get("similar_incidents")
        if "similar_incidents" in data
        else data.get("similar_past_incidents")
    )
    similar_incidents = _normalize_similar(
        raw_similar, memories, memory_allowed, lookup
    )

    raw_steps = (
        data.get("recommended_steps")
        if "recommended_steps" in data
        else data.get("steps") or data.get("recommendations")
    )
    recommended_steps = _normalize_steps(raw_steps)

    confidence = _normalize_confidence(data.get("confidence"))

    return {
        "summary": summary,
        "possible_causes": possible_causes,
        "historical_evidence": historical_evidence,
        "hypotheses": hypotheses,
        "similar_incidents": similar_incidents,
        "recommended_steps": recommended_steps,
        "confidence": confidence,
    }


def _call_groq_chat(client: Any, model: str, messages: list[dict[str, str]]) -> Any:
    try:
        return client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.2,
            max_tokens=2000,
            response_format={"type": "json_object"},
        )
    except BadRequestError as exc:
        lowered = str(exc).lower()
        if "response_format" in lowered or "json" in lowered:
            return client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.2,
                max_tokens=2000,
            )
        raise


def investigate_incident(
    description: str,
    use_memory: bool = True,
    bank_id: str | None = None,
) -> dict[str, Any]:
    """Investigate an incident with or without Hindsight memory.

    Args:
        description: Pasted error/log text or a short incident description.
        use_memory: When False, skips Hindsight entirely (no-memory baseline)
            and tells the model no history is available.
        bank_id: Optional override for the Hindsight memory bank.

    Returns a dictionary with ``ok``, ``error``, the recalled ``memories``, and
    a structured ``report`` (summary, possible causes, evidence, hypotheses,
    similar incidents, steps, confidence). API failures are returned as
    readable error messages, never raw stack traces.
    """
    original = str(description or "").strip()
    if not original:
        return {
            "ok": False,
            "error": "Please provide an incident description or log.",
            "description": "",
            "truncated": False,
            "use_memory": bool(use_memory),
            "memory_used": False,
            "memories": [],
            "memory_error": None,
            "report": None,
            "model": get_groq_model(),
        }

    truncated = len(original) > _max_log_chars()
    clean_description = truncate_log(original)

    memories: list[dict[str, Any]] = []
    memory_error: str | None = None
    if use_memory:
        recall_result = recall_incidents(clean_description, bank_id=bank_id)
        if recall_result["ok"]:
            memories = recall_result["results"]
        else:
            memory_error = recall_result["error"]

    memory_allowed = bool(use_memory and memories)
    model = get_groq_model()

    base_result: dict[str, Any] = {
        "ok": False,
        "error": None,
        "description": clean_description,
        "truncated": truncated,
        "use_memory": bool(use_memory),
        "memory_used": memory_allowed,
        "memories": memories,
        "memory_error": memory_error,
        "report": None,
        "model": model,
    }

    key = _groq_api_key()
    if not key:
        base_result["error"] = (
            "Groq is not configured. Set GROQ_API_KEY in .env."
        )
        return base_result

    user_prompt = _build_user_prompt(
        clean_description,
        memories,
        bool(use_memory),
        memory_error,
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    client = None
    try:
        client = Groq(api_key=key)
        completion = _call_groq_chat(client, model, messages)
        choices = getattr(completion, "choices", None) or []
        if not choices:
            base_result["error"] = "Groq returned no investigation response."
            return base_result
        message = getattr(choices[0], "message", None)
        raw_content = getattr(message, "content", None) if message is not None else None
        try:
            parsed = _parse_json_object(raw_content or "")
        except ValueError as exc:
            base_result["error"] = (
                f"Could not read the investigation report from Groq: {exc}"
            )
            return base_result
        report = _normalize_report(parsed, memories, memory_allowed)
        base_result["ok"] = True
        base_result["report"] = report
        return base_result
    except Exception as exc:
        base_result["error"] = _readable_groq_error(exc)
        return base_result
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
