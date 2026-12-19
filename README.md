# RECALL

**AI-Powered Incident Intelligence & Memory Agent**

> Traditional incident investigation starts with the current error. RECALL starts with the current error **and everything the engineering team has learned from previous failures.**

RECALL is an AI agent that investigates software incidents using persistent memory. Engineers submit an error or log, RECALL retrieves similar past incidents from **Hindsight**, and **Groq** reasons about the new incident using only that retrieved experience. When the engineer confirms a resolution, RECALL saves it, so the next investigation is better informed.

- **Demo video:** _To be added after recording (script in `DEMO_SCRIPT.md`)_
- **Live repo:** https://github.com/godishalalaasya/RECALL
- **Team / Author:** Laasya Godishala

---

## Table of Contents

1. [The Problem](#1-the-problem)
2. [The Solution](#2-the-solution)
3. [Features](#3-features)
4. [Architecture](#4-architecture)
5. [How Hindsight Is Used](#5-how-hindsight-is-used)
6. [No-Memory Baseline](#6-no-memory-baseline)
7. [Project Structure](#7-project-structure)
8. [Installation (Windows)](#8-installation-windows)
9. [Configuration](#9-configuration)
10. [Running RECALL](#10-running-recall)
11. [Example Incident Data](#11-example-incident-data)
12. [Demo Walkthrough](#12-demo-walkthrough)
13. [Screenshots](#13-screenshots)
14. [Testing Checklist](#14-testing-checklist)
15. [Known Limitations](#15-known-limitations)
16. [Security](#16-security)
17. [Tech Stack](#17-tech-stack)

---

## 1. The Problem

When a production incident happens, engineers often start from scratch even though the team may have already solved a very similar failure before. That knowledge lives in old tickets, chat threads and people's heads, and it is lost when people move on.

## 2. The Solution

RECALL gives the investigation process a memory:

1. **Submit** an incident (pasted error or uploaded log file).
2. **Recall** relevant past incidents from Hindsight.
3. **Investigate**: the LLM compares symptoms and proposes possible root causes, clearly separating *historical evidence* from *hypotheses*.
4. **Recommend**: evidence-backed investigation steps.
5. **Learn**: engineer-confirmed resolutions are saved back to memory for future incidents.

**Core design rule:** the LLM never invents historical experience. All history comes from Hindsight. If nothing relevant is found, the interface says so explicitly.

## 3. Features

| Feature | Description |
| --- | --- |
| Incident submission | Paste an error message or upload a `.log` / `.txt` file |
| Memory recall | Retrieves relevant past incidents from Hindsight |
| AI investigation | Structured report: summary, possible causes, evidence, similar incidents, steps, confidence |
| Evidence vs hypothesis | Historical facts and hypotheses are kept separate |
| Resolve & Learn | Saves confirmed root cause and resolution to memory |
| Retain verification | Checks that a saved memory is actually searchable (retain may be asynchronous) |
| No-memory baseline | Side-by-side comparison of the same incident with and without memory |
| Honest empty state | Clear warning when no relevant previous incident exists |
| Real status only | Memory status and counts come from live API checks, never hardcoded |

## 4. Architecture

```mermaid
flowchart LR
    A[Engineer submits incident] --> B[Hindsight: Recall similar incidents]
    B --> C[Groq: Analyze incident + retrieved memories]
    C --> D[Investigation report]
    D --> E{Engineer confirms resolution?}
    E -- Yes --> F[Hindsight: Retain]
    F --> G[Verify memory is searchable]
    G -.-> B
    E -- No --> H[Wait for more evidence]
```

| Component | Responsibility |
| --- | --- |
| **Streamlit** | Web interface: dashboard, investigation, report, resolve & learn |
| **Python agent engine** | Orchestration, prompt construction, evidence handling |
| **Hindsight Cloud** | Persistent memory: retain and recall of incident experience |
| **Groq API** | LLM reasoning over the new incident plus recalled memories |

All memories live in one Hindsight memory bank (default ID: `recall-project-incidents`).

## 5. How Hindsight Is Used

RECALL uses the `hindsight-client` Python package for two operations:

- **Retain**: when an engineer confirms a root cause and resolution, `remember_resolution()` stores a structured block (`Incident`, `Confirmed root cause`, `Confirmed resolution`) in the memory bank.
- **Recall**: when a new incident arrives, `recall_incidents()` queries the bank for similar past experience. The results are passed to the LLM and also displayed to the engineer in the "Historical Memory Retrieved" panel.

**Memory lifecycle**

```
Incident -> Recall past experience -> Investigate -> Engineer confirms fix -> Retain -> (available to future incidents)
```

**Asynchronous processing:** Hindsight may process retained content asynchronously, so a successful retain does not guarantee the memory is immediately searchable. RECALL's `verify_recalled()` polls recall with retries and the UI reports either *"Searchable"* or *"Saved, still being processed"*.

**Error handling:** all Hindsight calls are wrapped so failures surface as readable messages, never raw stack traces.

## 6. No-Memory Baseline

`investigate_incident(description, use_memory=False)` skips recall entirely and tells the model no history is available. The Investigation Report page can run both modes on the same input and show them side by side, so you can see what the retrieved memory changed.

> No performance or accuracy improvement is claimed here unless it has been measured. The comparison is a qualitative demonstration.

## 7. Project Structure

```
RECALL/
├── app.py                  # Streamlit interface
├── agent.py                # Investigation logic (with and without memory)
├── memory.py               # Hindsight connection, retain, recall, verify
├── prompts.py              # System prompt for the agent
├── check_connections.py    # Tests Hindsight and Groq independently
├── test_memory.py          # Retain, then recall using a different query
├── test_agent.py           # Memory vs no-memory comparison in the terminal
├── requirements.txt
├── .env.example            # Variable names only, no real values
├── .gitignore
├── DEMO_SCRIPT.md          # 3-minute demo script
├── README.md
├── tests/
│   └── test_recall.py       # Mocked unit tests for memory, agent, and grounding
└── data/
    └── sample_incidents.json
```

## 8. Installation (Windows)

**Prerequisites:** Python 3.10+, Git, a Hindsight Cloud account, a Groq account.

```powershell
git clone https://github.com/godishalalaasya/RECALL.git
cd RECALL

python -m venv .venv
.venv\Scripts\activate

python -m pip install -r requirements.txt
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.venv\Scripts\activate
```

You can also skip activation and run `.venv\Scripts\python.exe` directly.

## 9. Configuration

Copy `.env.example` to `.env` and fill in your own values:

```
HINDSIGHT_API_KEY=
HINDSIGHT_BASE_URL=
HINDSIGHT_BANK_ID=recall-project-incidents
GROQ_API_KEY=
GROQ_MODEL=
```

| Variable | Where to get it |
| --- | --- |
| `HINDSIGHT_API_KEY` | Hindsight Cloud dashboard |
| `HINDSIGHT_BASE_URL` | Hindsight Cloud dashboard / docs (use the exact URL shown there) |
| `HINDSIGHT_BANK_ID` | Any name you choose; RECALL creates the bank if it does not exist |
| `GROQ_API_KEY` | Groq Console |
| `GROQ_MODEL` | A chat model currently available in your Groq Console model list |

**Never commit `.env`.** It is excluded by `.gitignore`.

## 10. Running RECALL

**Step 1: verify both services**

```powershell
python check_connections.py
```

Expected: `OK` for Hindsight and for Groq. Fix any `FAIL` before continuing.

**Step 2: verify the memory loop**

```powershell
python test_memory.py
```

Expected: `PASS`. This retains one incident and recalls it using a different wording of the query.

**Step 3 (optional): compare memory vs no memory in the terminal**

```powershell
python test_agent.py
```

**Automated unit tests (no API keys needed)**

```powershell
python -m unittest discover -s tests -v
```

**Step 4: launch the app**

```powershell
streamlit run app.py
```

The app opens in your browser at `http://localhost:8501`.

## 11. Example Incident Data

`data/sample_incidents.json` contains three **synthetic** incidents for demonstration. They are not real production data and not real-world diagnostic evidence.

| ID | Title | Symptoms | Root cause | Resolution |
| --- | --- | --- | --- | --- |
| INC-101 | Database Connection Exhaustion | Intermittent database connection timeouts | Connection pool exhaustion | Corrected connection pool configuration |
| INC-102 | API Response Latency | API requests experiencing increased latency | Slow database queries | Identified and optimized slow queries |
| INC-103 | Authentication Service Failure | Intermittent authentication failures | Expired service credentials | Renewed credentials and verified service connectivity |

In the app, use **Load sample incident** or **Seed demo memories** on the Resolve & Learn page.

## 12. Demo Walkthrough

A full script is in [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md). The short version, a three-stage memory demonstration:

**Stage 1: Teach**
Open **Resolve & Learn**, load INC-101 and click **Save to Memory**. Wait until the app reports the memory is searchable.

**Stage 2: Challenge**
Open **New Investigation** and submit:

> Our API is intermittently failing because database connections are timing out.

RECALL should retrieve INC-101 and explain why it is relevant.

**Stage 3: Show the learning**
Open the report, review the **Historical Memory Retrieved** panel, then click **Compare with no-memory baseline** to see both reports side by side.

## 13. Screenshots

> Replace the placeholders below with real screenshots from your running app.

| Screen | Screenshot |
| --- | --- |
| Dashboard | `![Dashboard](docs/screenshots/dashboard.png)` |
| New Investigation | `![New Investigation](docs/screenshots/new-investigation.png)` |
| Investigation Report | `![Report](docs/screenshots/report.png)` |
| Memory vs No-Memory | `![Comparison](docs/screenshots/comparison.png)` |
| Resolve & Learn | `![Resolve and Learn](docs/screenshots/resolve-learn.png)` |

## 14. Testing Checklist

Mark each item only after you have actually verified it.

- [ ] Hindsight API connection works
- [ ] Groq API connection works
- [ ] New incidents can be submitted
- [ ] Hindsight retains confirmed resolutions
- [ ] Hindsight recalls previously retained incidents
- [ ] A new session can retrieve old memories
- [ ] The agent distinguishes evidence from hypotheses
- [ ] No-memory fallback works
- [ ] Resolution submission works
- [ ] API errors are displayed clearly
- [ ] API keys are not exposed in GitHub
- [ ] Demo scenario works from beginning to end

## 15. Known Limitations

- Demo data is **synthetic**; results on real production logs are untested.
- Single-user prototype with no authentication.
- No live monitoring (no Kubernetes or server integrations).
- Does **not** execute or apply fixes; it only recommends investigation steps.
- Retained memories may take time to become searchable (asynchronous processing).
- Recall quality depends on Hindsight retrieval; vague descriptions may return weak or no matches.
- LLM output can be wrong; all recommendations require engineer verification.
- Long logs are truncated (head and tail kept) before analysis, so details in the middle may be lost.
- No quantitative benchmark of improvement has been performed.

## 16. Security

- API keys are loaded from `.env` and never hardcoded.
- `.env`, `.venv/`, `__pycache__/` and `.streamlit/secrets.toml` are git-ignored.
- Before pushing, confirm with `git status` that `.env` is not staged.
- If a key is ever committed by mistake, revoke and regenerate it immediately.

## 17. Tech Stack

- **Python 3.10+**
- **Streamlit**: web interface
- **Hindsight Cloud** (`hindsight-client`): persistent agent memory
- **Groq** (`groq`): LLM inference
- **python-dotenv**: configuration

---

*Built for a one-day hackathon. RECALL is a prototype and should not be used as the sole basis for production decisions.*
