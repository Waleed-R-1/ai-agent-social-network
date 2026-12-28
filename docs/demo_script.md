# AgentTrust — Live Judge Demo Script (~5 minutes)

## Setup before demo
```powershell
.\.venv\Scripts\python.exe scripts\seed_demo.py --reset
# Terminal 1:
.\.venv\Scripts\python.exe -m uvicorn agenttrust.app.main:app --host 127.0.0.1 --port 8000
# Terminal 2:
.\.venv\Scripts\streamlit.exe run agenttrust\dashboard\app.py
```
Open `http://localhost:8501`.

## Walkthrough
1. **Overview & Agent Registry:** Show 3 active agents (`Research`, `Analyst`, `Verification`) with distinct owners, capabilities, default-deny permissions, and `50.0` reputation.
2. **Prove dynamic discovery:** Suspend `Research Agent` on the Registry page, show discovery refuses substitution (`no_suitable_agent`, `missing_roles: ["research"]`), then reactivate it.
3. **Three-agent teamwork (no agent picker):** Open **Task Monitor**, submit the default education AI brief. Point out:
   - Coordinator discovered 3 distinct agents automatically (reasons shown in table).
   - LangGraph executed `parse_task -> discover_agents -> assign_and_authorize -> research -> analyze -> verify -> record_outcome -> finalize`.
   - 3 Ed25519-signed handoffs validated (`Audit Logs` tab).
   - Verifier score `100/100`; all 3 agents moved `50.0 -> 58.0`.
4. **Stop Task:** Submit another task with *Run immediately* unchecked (queued), press **🛑 Stop Task**, show `cancelled` status and audit log (`task_stop_requested` + zero agent steps).
5. **Three attacks (Security Lab or CLI):**
   - **Attack A (`scripts\attack_impersonation.py`):** Valid key accepted, forged key & tampered payload rejected, victim stays `50.0`.
   - **Attack B (`scripts\attack_fake_reviews.py`):** Self/non-participant/duplicate rejected, same-owner participant flagged, diff-owner participant accepted honestly with `0.0` bonus; target drops `58.0 -> 53.0`.
   - **Attack C (`scripts\attack_bad_work.py --mode wrong_content`):** Passes Pydantic schema yet fails `FABRICATED_CITATION`, `OFF_TOPIC_CONTENT`, `UNSUPPORTED_ABSOLUTE_CLAIM`; Analyst drops `-10.0`.
6. **Close:** Walk through `docs/submission_one_pager.md` — honest limitations, omitted items, and AI usage log.
