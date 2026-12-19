# RECALL — 3-Minute Demo Script

**Before the timer starts**
1. `python check_connections.py` → confirm `Hindsight: OK` and `Groq: OK`.
2. `streamlit run app.py` and open `http://localhost:8501`.
3. Open the **Dashboard** so the live Hindsight and Groq status checks are visible.
4. Keep the app and your notes on synthetic incident data only. Never paste real secrets or customer data.

---

## 0:00–0:20 — Problem & product
**Say:**
> "When an incident happens, engineers usually start from scratch, even if the team solved a similar failure before. RECALL is an incident agent with persistent memory. It recalls similar past incidents from Hindsight, reasons with Groq, and stores engineer-confirmed resolutions for next time."

**Show:** Dashboard header and the live status cards. Point out that status and memory count come from live API checks.

---

## 0:20–1:00 — Stage 1: Teach the memory
**Do:**
1. Open **Resolve & Learn**.
2. Click **Load sample incident**, choose `INC-101 Database Connection Exhaustion`.
3. Point out the synthetic incident fields: symptoms, confirmed root cause ("Connection pool exhaustion"), and confirmed resolution ("Corrected connection pool configuration").
4. Tick the engineer-confirmation checkbox and click **Save to Memory**.
5. Wait for the verification status: **Searchable**.

**Say:**
> "This is an engineer-confirmed resolution. RECALL retains a structured memory in Hindsight and then verifies it is actually searchable. If Hindsight is still processing it, the app honestly says 'Saved, still being processed' instead of pretending it is ready."

*Optional shortcut:* Click **Seed demo memories** to load all three synthetic incidents. Expected statuses are **Searchable** or **Saved, still being processed**.

---

## 1:00–1:40 — Stage 2: Challenge with a new incident
**Do:**
1. Open **New Investigation**.
2. Keep **Use Hindsight memory** checked.
3. Paste:

> Our API is intermittently failing because database connections are timing out.

4. Click **Investigate**.
5. On the **Investigation Report**, open the **Historical Memory Retrieved** panel. It should show memory from `INC-101`.

**Say:**
> "The engineer only describes the new symptoms. The only historical facts in this investigation come from Hindsight. If Hindsight had returned nothing, RECALL would say so explicitly instead of inventing a past incident."

---

## 1:40–2:20 — Stage 3: Evidence vs hypotheses + baseline
**Do:**
1. Scroll through the report:
   - **Summary**
   - **Historical Evidence (from Hindsight only)**
   - **Similar Incidents**
   - **Possible Causes** with each cause tagged as *Historical evidence* or *Hypothesis*
   - **Recommended Investigation Steps**
   - **Confidence**
2. Click **Compare with no-memory baseline**.

**Say:**
> "RECALL keeps historical facts separate from hypotheses. The left column used recalled Hindsight memory; the right column skipped Hindsight entirely. This is a qualitative side-by-side comparison, not a measured accuracy claim."

---

## 2:20–2:50 — Stage 4: Close the loop
**Do:**
1. From the report, click **Resolve & Learn** (or open it in the sidebar).
2. Enter a new root cause and resolution after engineer confirmation, then save.
3. Mention the live memory count updates from Hindsight on the Dashboard.

**Say:**
> "Once an engineer confirms the fix, RECALL writes the lesson back to Hindsight, so the next investigation can recall it. RECALL only recommends steps — it never executes fixes."

---

## 2:50–3:00 — Honest limits + close
**Say:**
> "This is a prototype using synthetic demo data. It has no authentication, no live monitoring integrations, and recommendations require engineer verification. Memory quality depends on Hindsight recall, and retained memories can take time to become searchable."

**Show:** README Known Limitations section briefly.

---

## Fallbacks during the demo

| Situation | What to show / say |
| --- | --- |
| Hindsight connection fails | Dashboard shows **Unavailable / Not configured** with a readable error. Fix `.env` before demo. |
| Hindsight returns no memories | Investigation Report shows a clear "no relevant previous incidents" warning; no historical evidence is fabricated. |
| Retain succeeds but recall is not ready | Resolve & Learn shows **Saved, still being processed** after polling. Wait and run recall again. |
| Groq fails | App displays a readable API error (no stack trace). Check `GROQ_API_KEY` and `GROQ_MODEL` with `python check_connections.py`. |
| No-memory comparison | Click **Compare with no-memory baseline** from a memory-enabled report. |
