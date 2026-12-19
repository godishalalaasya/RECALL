"""Streamlit interface for RECALL — Incident Intelligence & Memory Agent."""

from __future__ import annotations

from typing import Any

import streamlit as st
from dotenv import load_dotenv

from agent import check_groq_connection, get_groq_model, investigate_incident
from memory import (
    get_bank_id,
    get_memory_status,
    load_sample_incidents,
    remember_resolution,
    seed_demo_memories,
    verify_recalled,
)

load_dotenv()

st.set_page_config(
    page_title="RECALL — Incident Intelligence & Memory Agent",
    page_icon="🧠",
    layout="wide",
)

PAGES = [
    "Dashboard",
    "New Investigation",
    "Investigation Report",
    "Resolve & Learn",
]

_PENDING_FIELD_MAP = {
    "_pending_incident_text": "incident_text",
    "_pending_resolve_incident_id": "resolve_incident_id",
    "_pending_resolve_description": "resolve_description",
    "_pending_resolve_root_cause": "resolve_root_cause",
    "_pending_resolve_resolution": "resolve_resolution",
}

_DEFAULTS = {
    "incident_text": "",
    "resolve_incident_id": "",
    "resolve_description": "",
    "resolve_root_cause": "",
    "resolve_resolution": "",
    "last_result": None,
    "last_result_baseline": None,
    "last_save_result": None,
    "last_seed_results": None,
}


def _init_state() -> None:
    if "_next_page" in st.session_state:
        st.session_state["nav"] = st.session_state.pop("_next_page")
    st.session_state.setdefault("nav", "Dashboard")
    for key, value in _DEFAULTS.items():
        st.session_state.setdefault(key, value)
    for pending_key, target_key in _PENDING_FIELD_MAP.items():
        if pending_key in st.session_state:
            st.session_state[target_key] = st.session_state.pop(pending_key)


_init_state()


def _go_to(page: str) -> None:
    st.session_state["_next_page"] = page
    st.rerun()


def _render_sidebar(memory_status: dict[str, Any]) -> str:
    with st.sidebar:
        st.title("🧠 RECALL")
        st.caption("Incident Intelligence & Memory Agent")
        page = st.radio("Navigate", PAGES, key="nav")
        st.divider()
        st.markdown("**Live status**")
        if memory_status.get("connected"):
            count = memory_status.get("memory_count")
            count_label = f"{count} memories" if count is not None else "count unavailable"
            st.success(f"Hindsight: Connected\n\n{count_label}")
        elif memory_status.get("status") == "Not configured":
            st.warning("Hindsight: Not configured")
        else:
            st.error(f"Hindsight: {memory_status.get('status', 'Unavailable')}")
        if memory_status.get("error") and not memory_status.get("connected"):
            st.caption(memory_status["error"])
        st.caption(f"Bank: `{memory_status.get('bank_id') or get_bank_id()}`")
        st.divider()
        st.caption(
            "Historical facts come only from Hindsight. RECALL never invents "
            "past incidents and never applies fixes."
        )
    return page


def _render_dashboard(memory_status: dict[str, Any]) -> None:
    st.title("RECALL")
    st.subheader("AI-Powered Incident Intelligence & Memory Agent")
    st.write(
        "RECALL investigates a new production incident using persistent memory. "
        "It recalls similar past incidents from **Hindsight**, asks **Groq** to "
        "reason over the new incident plus that retrieved experience, and stores "
        "engineer-confirmed resolutions so the next investigation remembers."
    )

    left, right = st.columns(2)
    with left:
        with st.container(border=True):
            st.markdown("### Hindsight memory")
            if memory_status.get("connected"):
                count = memory_status.get("memory_count")
                metric_col1, metric_col2 = st.columns(2)
                metric_col1.metric("Status", "Connected")
                metric_col2.metric(
                    "Memories in bank",
                    count if count is not None else "—",
                )
                version = memory_status.get("api_version")
                details = f"Bank: `{memory_status.get('bank_id')}`"
                if version:
                    details += f" · API version: `{version}`"
                st.caption(details)
            elif memory_status.get("status") == "Not configured":
                st.warning("Not configured")
                st.write(memory_status.get("error"))
            else:
                st.error(memory_status.get("status", "Unavailable"))
                st.write(memory_status.get("error"))
    with right:
        with st.container(border=True):
            st.markdown("### Groq reasoning")
            with st.spinner("Checking Groq connection..."):
                groq_ok, groq_message = check_groq_connection()
            if groq_ok:
                st.success("Connected")
                st.caption(groq_message)
            else:
                st.error("Not available")
                st.write(groq_message)
            st.caption(f"Configured model: `{get_groq_model()}`")

    st.divider()
    action1, action2, action3 = st.columns(3)
    with action1:
        if st.button("Start a new investigation", type="primary", use_container_width=True):
            _go_to("New Investigation")
    with action2:
        if st.button("Teach RECALL a resolution", use_container_width=True):
            _go_to("Resolve & Learn")
    with action3:
        if st.button("Seed demo memories", use_container_width=True):
            samples = load_sample_incidents()
            if not samples:
                st.error("No sample incidents found in data/sample_incidents.json.")
            else:
                with st.spinner("Seeding synthetic demo incidents into Hindsight..."):
                    st.session_state["last_seed_results"] = seed_demo_memories(
                        samples, verify=True
                    )
                st.session_state["_next_page"] = "Resolve & Learn"
                st.rerun()

    st.markdown("### How it works")
    steps = st.columns(4)
    steps[0].markdown(
        "**1. Submit**\n\nPaste an error or upload a `.log` / `.txt` file."
    )
    steps[1].markdown(
        "**2. Recall**\n\nHindsight returns similar past incidents, if any."
    )
    steps[2].markdown(
        "**3. Investigate**\n\nGroq separates historical evidence from hypotheses."
    )
    steps[3].markdown(
        "**4. Learn**\n\nEngineer-confirmed resolutions are retained and verified."
    )

    st.info(
        "Core design rule: the LLM never invents historical experience. All "
        "history comes from Hindsight. If no relevant memory is found, the app "
        "says so explicitly."
    )


def _render_new_investigation(memory_status: dict[str, Any]) -> None:
    st.title("New Investigation")
    st.caption(
        "Paste an incident description, error message, or log. Long logs keep "
        "their head and tail so very large inputs stay manageable."
    )

    samples = load_sample_incidents()
    if samples:
        sample_col, load_col = st.columns([4, 1])
        sample_labels = [f"{s.get('id', '')} — {s.get('title', '')}" for s in samples]
        with sample_col:
            selected_sample = st.selectbox(
                "Example incident data (synthetic)",
                sample_labels,
                key="new_sample_select",
            )
        with load_col:
            st.write("")
            if st.button("Load sample", use_container_width=True):
                sample = samples[sample_labels.index(selected_sample)]
                sample_text = (
                    f"{sample.get('id', '')} — {sample.get('title', '')}\n"
                    f"{sample.get('symptoms', '')}"
                )
                st.session_state["_pending_incident_text"] = sample_text.strip()
                st.rerun()

    uploaded = st.file_uploader(
        "Upload a log file (.log or .txt)",
        type=["log", "txt"],
        key="incident_upload",
    )
    if uploaded is not None:
        try:
            file_text = uploaded.getvalue().decode("utf-8", errors="replace")
        except Exception:
            file_text = None
        if file_text is None:
            st.error("Could not read the uploaded file as text.")
        else:
            st.caption(f"{uploaded.name}: {len(file_text):,} characters")
            if st.button("Load uploaded file into incident box"):
                st.session_state["_pending_incident_text"] = file_text
                st.rerun()

    incident_text = st.text_area(
        "Incident description, error message, or log",
        key="incident_text",
        height=280,
        placeholder=(
            "e.g. Our API is intermittently failing because database "
            "connections are timing out..."
        ),
    )
    use_memory = st.checkbox(
        "Use Hindsight memory (uncheck for no-memory baseline)",
        value=True,
        key="use_memory_toggle",
    )

    if use_memory and not memory_status.get("connected"):
        st.warning(
            f"Hindsight memory is not available right now: "
            f"{memory_status.get('error')} You can still run without memory."
        )

    if st.button("Investigate", type="primary"):
        if not incident_text.strip():
            st.error("Please paste an incident description or load/upload a file first.")
        else:
            with st.spinner(
                "Recalling past incidents from Hindsight and investigating with Groq..."
            ):
                result = investigate_incident(incident_text, use_memory=use_memory)
            st.session_state["last_result"] = result
            st.session_state["last_result_baseline"] = None
            st.session_state["last_original_text"] = incident_text
            _go_to("Investigation Report")


def _render_report_body(report: dict[str, Any]) -> None:
    st.markdown("#### Summary")
    st.write(report.get("summary") or "No summary returned.")

    st.markdown("#### Historical Evidence (from Hindsight only)")
    evidence = report.get("historical_evidence") or []
    if not evidence:
        st.warning(
            "No historical evidence was available from Hindsight for this "
            "investigation. Nothing here is presented as past incident experience."
        )
    else:
        for item in evidence:
            ref = item.get("ref") or item.get("memory_id") or "?"
            st.markdown(f"- **[{ref}]** {item.get('fact', '')}")

    st.markdown("#### Similar Incidents (from Hindsight only)")
    similar = report.get("similar_incidents") or []
    if not similar:
        st.caption("No similar past incidents were found in Hindsight.")
    else:
        for item in similar:
            ref = item.get("ref") or item.get("memory_id") or "?"
            title = item.get("title") or "Retrieved incident"
            why = item.get("why_relevant") or ""
            st.markdown(f"- **[{ref}] {title}**" + (f" — {why}" if why else ""))

    st.markdown("#### Possible Causes")
    causes = report.get("possible_causes") or []
    if not causes:
        st.caption("No possible causes were returned.")
    else:
        for cause in causes:
            if cause.get("evidence_type") == "historical_evidence":
                badge = ":green[**Historical evidence**]"
            else:
                badge = ":orange[**Hypothesis**]"
            refs = cause.get("memory_refs") or []
            ref_suffix = f" _(memory: {', '.join(refs)})_" if refs else ""
            st.markdown(
                f"- {badge} — **{cause.get('cause', '')}**{ref_suffix}"
            )
            reasoning = cause.get("reasoning")
            if reasoning:
                st.markdown(f"  {reasoning}")

    st.markdown("#### Hypotheses / Open Questions")
    hypotheses = report.get("hypotheses") or []
    if not hypotheses:
        st.caption("None listed.")
    else:
        for hypothesis in hypotheses:
            st.markdown(f"- {hypothesis}")

    st.markdown("#### Recommended Investigation Steps")
    steps = report.get("recommended_steps") or []
    if not steps:
        st.caption("No recommended steps were returned.")
    else:
        for index, step in enumerate(steps, 1):
            st.markdown(f"{index}. {step}")
    st.caption(
        "Recommendations require engineer verification. RECALL does not execute "
        "or apply fixes."
    )

    confidence = report.get("confidence") or {}
    level = str(confidence.get("level") or "unknown").upper()
    st.markdown("#### Confidence")
    st.markdown(f"**{level}**")
    if confidence.get("reason"):
        st.write(confidence["reason"])


def _render_compact_report(
    label: str,
    result: dict[str, Any] | None,
    memory_label: str,
) -> None:
    with st.container(border=True):
        st.markdown(f"#### {label}")
        if result is None:
            st.caption("Not run.")
            return
        if not result.get("ok"):
            st.error(result.get("error") or "Investigation failed.")
            return
        report = result["report"]
        st.caption(memory_label)
        st.markdown("**Summary**")
        st.write(report.get("summary") or "No summary returned.")
        st.markdown("**Historical evidence**")
        evidence = report.get("historical_evidence") or []
        if not evidence:
            st.caption("None — no historical evidence added.")
        else:
            for item in evidence:
                ref = item.get("ref") or item.get("memory_id") or "?"
                st.markdown(f"- **[{ref}]** {item.get('fact', '')}")
        st.markdown("**Possible causes**")
        causes = report.get("possible_causes") or []
        if not causes:
            st.caption("None returned.")
        else:
            for cause in causes:
                badge = (
                    ":green[Historical evidence]"
                    if cause.get("evidence_type") == "historical_evidence"
                    else ":orange[Hypothesis]"
                )
                st.markdown(f"- {badge} — {cause.get('cause', '')}")
        st.markdown("**Recommended steps**")
        steps = report.get("recommended_steps") or []
        if not steps:
            st.caption("None returned.")
        else:
            for index, step in enumerate(steps, 1):
                st.markdown(f"{index}. {step}")
        confidence = report.get("confidence") or {}
        st.markdown(
            f"**Confidence:** {str(confidence.get('level') or 'unknown').upper()}"
        )


def _render_report() -> None:
    st.title("Investigation Report")
    result = st.session_state.get("last_result")
    if not result:
        st.info("No investigation has been run yet.")
        if st.button("Start a new investigation", type="primary"):
            _go_to("New Investigation")
        return

    if result.get("truncated"):
        st.warning(
            "The submitted text was long and was truncated before analysis "
            "(head and tail kept). Some middle-of-log details may be missing."
        )

    if not result.get("ok"):
        st.error(result.get("error") or "Investigation failed.")
        if result.get("memory_error"):
            st.warning(f"Hindsight recall: {result['memory_error']}")
        if st.button("Back to New Investigation"):
            _go_to("New Investigation")
        return

    if not result.get("use_memory"):
        st.info(
            "No-memory baseline: Hindsight was not queried and no historical "
            "experience was provided to the model."
        )
    elif result.get("memory_error"):
        st.warning(
            f"Hindsight recall was unavailable for this run: "
            f"{result['memory_error']}"
        )

    memories = result.get("memories") or []
    if result.get("use_memory"):
        panel_label = (
            f"Historical Memory Retrieved ({len(memories)})"
            if memories
            else "Historical Memory Retrieved (0)"
        )
        with st.expander(panel_label, expanded=True):
            if not memories:
                st.warning(
                    "No relevant previous incidents were found in Hindsight for "
                    "this incident. The report contains no historical evidence."
                )
            else:
                for index, memory in enumerate(memories, 1):
                    st.markdown(
                        f"**M{index}** · Hindsight id: `{memory.get('id') or 'unknown'}` "
                        f"· type: `{memory.get('type') or 'unknown'}`"
                    )
                    st.write(memory.get("text") or "")
                    if memory.get("context"):
                        st.caption(f"Context: {memory.get('context')}")
                    if memory.get("tags"):
                        st.caption(
                            "Tags: " + ", ".join(str(t) for t in memory["tags"])
                        )
                    if index < len(memories):
                        st.divider()
    else:
        st.info("Hindsight memory was not queried in this run.")

    description = result.get("description") or ""
    with st.expander("Submitted incident"):
        st.code(description, language=None)

    st.divider()
    _render_report_body(result["report"])
    st.divider()

    action_col1, action_col2, action_col3 = st.columns(3)
    if result.get("use_memory"):
        with action_col1:
            if st.button("Compare with no-memory baseline", use_container_width=True):
                with st.spinner("Running no-memory baseline on the same incident..."):
                    baseline = investigate_incident(description, use_memory=False)
                st.session_state["last_result_baseline"] = baseline
    else:
        with action_col1:
            if st.button("Run with Hindsight memory", use_container_width=True):
                with st.spinner("Recalling memories and re-running investigation..."):
                    memory_result = investigate_incident(description, use_memory=True)
                st.session_state["last_result_baseline"] = result
                st.session_state["last_result"] = memory_result
                st.rerun()
    with action_col2:
        if st.button("Resolve & Learn", use_container_width=True):
            st.session_state["_pending_resolve_incident_id"] = ""
            st.session_state["_pending_resolve_description"] = description
            st.session_state["_pending_resolve_root_cause"] = ""
            st.session_state["_pending_resolve_resolution"] = ""
            _go_to("Resolve & Learn")
    with action_col3:
        if st.button("New Investigation", use_container_width=True):
            _go_to("New Investigation")

    baseline_result = st.session_state.get("last_result_baseline")
    if result.get("use_memory") and baseline_result is not None:
        st.divider()
        st.subheader("Memory vs No-Memory Comparison")
        st.caption(
            "Same incident input, analyzed with recalled Hindsight memory on the "
            "left and without Hindsight memory on the right. This is a "
            "qualitative side-by-side demonstration, not a measured accuracy claim."
        )
        left_col, right_col = st.columns(2)
        with left_col:
            memory_caption = (
                f"Memory used: {len(result.get('memories') or [])} recalled "
                f"incident(s) from Hindsight."
            )
            _render_compact_report("With Hindsight memory", result, memory_caption)
        with right_col:
            _render_compact_report(
                "No-memory baseline",
                baseline_result,
                "Hindsight was skipped; no historical experience was provided.",
            )


def _render_seed_results() -> None:
    seed_results = st.session_state.get("last_seed_results")
    if not seed_results:
        return
    st.markdown("### Last seed results")
    for entry in seed_results:
        if entry.get("ok"):
            if entry.get("status") == "Searchable":
                st.success(f"{entry.get('id')} — Status: Searchable")
            else:
                st.warning(f"{entry.get('id')} — Status: {entry.get('status')}")
        else:
            st.error(f"{entry.get('id')} — Failed: {entry.get('error')}")


def _render_resolve_learn(memory_status: dict[str, Any]) -> None:
    st.title("Resolve & Learn")
    st.caption(
        "Save an engineer-confirmed root cause and resolution to Hindsight. "
        "RECALL then verifies that the saved memory is searchable."
    )

    samples = load_sample_incidents()
    if samples:
        sample_labels = [f"{s.get('id', '')} — {s.get('title', '')}" for s in samples]
        sample_col, load_col, seed_col = st.columns([4, 1, 1])
        with sample_col:
            selected_sample = st.selectbox(
                "Sample incident data (synthetic)",
                ["Select a sample incident..."] + sample_labels,
                key="resolve_sample_select",
            )
        with load_col:
            st.write("")
            if st.button("Load sample incident", use_container_width=True):
                if selected_sample == "Select a sample incident...":
                    st.warning("Choose a sample incident first.")
                else:
                    sample = samples[sample_labels.index(selected_sample)]
                    st.session_state["_pending_resolve_incident_id"] = str(
                        sample.get("id") or ""
                    )
                    st.session_state["_pending_resolve_description"] = (
                        f"{sample.get('title', '')}: {sample.get('symptoms', '')}"
                    ).strip()
                    st.session_state["_pending_resolve_root_cause"] = str(
                        sample.get("root_cause") or ""
                    )
                    st.session_state["_pending_resolve_resolution"] = str(
                        sample.get("resolution") or ""
                    )
                    st.rerun()
        with seed_col:
            st.write("")
            if st.button("Seed demo memories", use_container_width=True):
                with st.spinner(
                    "Retaining synthetic sample incidents and verifying searchability..."
                ):
                    st.session_state["last_seed_results"] = seed_demo_memories(
                        samples, verify=True
                    )
                st.rerun()
    else:
        st.info("No synthetic sample incidents were found in data/sample_incidents.json.")

    _render_seed_results()
    st.divider()

    if not memory_status.get("connected"):
        st.warning(
            f"Hindsight is not available: {memory_status.get('error')} "
            "Saving will fail until configuration/connectivity is fixed."
        )

    st.markdown("### Confirmed resolution")
    st.text_input(
        "Incident ID (optional)",
        key="resolve_incident_id",
        placeholder="INC-101",
    )
    st.text_area(
        "Incident description / symptoms",
        key="resolve_description",
        height=140,
        placeholder="What happened in the incident?",
    )
    st.text_area(
        "Confirmed root cause",
        key="resolve_root_cause",
        height=90,
        placeholder="Root cause confirmed by an engineer",
    )
    st.text_area(
        "Confirmed resolution",
        key="resolve_resolution",
        height=90,
        placeholder="Fix or remediation confirmed by an engineer",
    )
    confirmed = st.checkbox(
        "I confirm this root cause and resolution were verified by an engineer.",
        key="resolve_confirmed",
    )

    if st.button("Save to Memory", type="primary"):
        description = st.session_state.get("resolve_description", "").strip()
        incident_id = st.session_state.get("resolve_incident_id", "").strip()
        root_cause = st.session_state.get("resolve_root_cause", "").strip()
        resolution = st.session_state.get("resolve_resolution", "").strip()

        if not description or not root_cause or not resolution:
            st.error(
                "Please fill in the incident description, confirmed root cause, "
                "and confirmed resolution before saving."
            )
        elif not confirmed:
            st.error(
                "Please confirm that an engineer verified this root cause and "
                "resolution before saving to memory."
            )
        else:
            with st.spinner("Retaining memory in Hindsight and verifying recall..."):
                remember = remember_resolution(
                    description=description,
                    root_cause=root_cause,
                    resolution=resolution,
                    incident_id=incident_id or None,
                )
                verification = None
                if remember["ok"]:
                    verification = verify_recalled(
                        query=description,
                        expected_text=f"{root_cause} {resolution}",
                        max_attempts=5,
                        delay_seconds=2.0,
                    )
            st.session_state["last_save_result"] = {
                "remember": remember,
                "verification": verification,
            }

    save_result = st.session_state.get("last_save_result")
    if save_result:
        remember = save_result.get("remember") or {}
        verification = save_result.get("verification")
        if not remember.get("ok"):
            st.error(f"Could not save to memory: {remember.get('error')}")
        elif verification is None:
            st.warning("Memory was retained, but verification did not run.")
        elif not verification.get("ok"):
            st.warning(
                "Memory was retained, but the searchability check failed: "
                f"{verification.get('error')}"
            )
        elif verification.get("searchable"):
            st.success(
                f"Saved to Hindsight — Status: {verification.get('status')}"
            )
            st.caption(
                "Future investigations can now recall this confirmed resolution."
            )
        else:
            st.warning(
                f"Saved to Hindsight — Status: {verification.get('status')}\n\n"
                "Hindsight may still be processing the memory. Try recalling "
                "again shortly."
            )


def main() -> None:
    memory_status = get_memory_status()
    page = _render_sidebar(memory_status)
    if page == "Dashboard":
        _render_dashboard(memory_status)
    elif page == "New Investigation":
        _render_new_investigation(memory_status)
    elif page == "Investigation Report":
        _render_report()
    elif page == "Resolve & Learn":
        _render_resolve_learn(memory_status)


if __name__ == "__main__":
    main()
