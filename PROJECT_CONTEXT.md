# PROJECT_CONTEXT.md

Living handoff for **AgentTrust** (Dumroo Hackathon 2026, Problem 2: Social Network for AI Agents).

| Field | Value |
| --- | --- |
| Last updated | 27 December 2026, 21:52 PKT (UTC+5) |
| Updated by | Antigravity (Batch 4 + strict judge final submission test) |
| Workspace | `C:\Users\WALEED\Desktop\DUMROO HACKTHON\AGENT` |
| Implementation status | **All 4 batches complete (Phases 1–9).** Ready for submission with honest disclosures. |
| Hackathon window | Starts 27 Dec 2026, 7:00 PM IST. Ends 28 Dec 2026, 7:00 PM IST. 24 hours. |

## Deliverables
- `README.md` (14 required sections)
- `docs/demo_script.md` (~5-minute live judge walkthrough)
- `docs/submission_one_pager.md` (29 lines / 532 words — fits on one printed page incl. AI log)
- `.env.example` (restored with placeholders only; verified model `gemini-3-flash-preview`)
- `scripts/seed_demo.py`, `scripts/attack_impersonation.py`, `scripts/attack_fake_reviews.py`, `scripts/attack_bad_work.py`
- `agenttrust/dashboard/app.py` (6 pages, `width="stretch"`, zero deprecation warnings)
- 40 passing pytest tests across 9 test modules

## Strict Judge Findings & Fixes Applied
1. **MISSING `.env.example` (caught by clean-copy test!):** User had renamed `.env.example` → `.env`. Recreated `.env.example` with empty placeholder key and verified `gemini-3-flash-preview`.
2. **Missing `sock_puppet_reputations_before` in `attack_fake_reviews.py`:** Added before/after dicts (`50.0 -> 45.0`).
3. **Impersonation report didn't note attacker reputation:** Added `attacker_reputation: "N/A (ephemeral unregistered key — not in registry)"`.
4. **Deprecated Streamlit `use_container_width=True`:** Replaced with `width="stretch"` across all 7 calls; retested all 6 pages with 0 exceptions and 0 deprecation warnings.
5. **Honest limitations disclosed in README & one-pager:**
   - Subtle false claim with real citation **passed** (`score=100`, `issues=[]`) — deterministic checks cannot perform semantic fact-checking.
   - Pre-task fake accounts can win alphabetical UUID tie-breaks when reputations tie (same-owner reviews still flagged, `0.0` bonus).
   - Different-owner participating reviews are accepted as records (mitigated: `0.0` score impact).
   - Live Gemini: `gemini-3.8-flash` hit HTTP `503` (overloaded); `gemini-2.5-flash` hit HTTP `404`; **`gemini-3-flash-preview` completed a full 3-agent live task in `15.1s` with `score=100`**.
   - Repeated `attack_bad_work.py` runs deduct `-10.0` per new task (`50 -> 40 -> 30`); run `seed_demo.py --reset` to restore `50/50/50`.
   - Zero secrets found across 63 submission files (excluding `.venv`, `.env`, `secrets/`, `*.db`, `*.pdf`).

## Latest Seeded Demo Agents (`agenttrust.db`)
- Research Agent: `agent-848001eaf010` (`owner-01fed495874e`, `50.0`)
- Analyst Agent: `agent-114640be4bc1` (`owner-937a7bfbe1c5`, `50.0`)
- Verification Agent: `agent-05a2941c2f2c` (`owner-e55d21e0c5bf`, `50.0`)

## Final AI Usage Log
| Tool / Model | Task | Issue Found | Fix / Verification |
| --- | --- | --- | --- |
| Cursor (_model: user to fill_) | Initial skeleton, DB, registry, discovery, 12 tests | SQLite FKs off, discarded demo keys, `research`/`analysis` collision, hardcoded brief | Kept base; fixed in Batch 1 (`23 passed`) |
| Antigravity (Gemini Helium High) | Step A + Batch 1 (Phases 1–3) | Missing `@contextmanager` on `session_scope`; raw-string warning | Fixed & re-ran (`23 passed` + live check) |
| Antigravity (Gemini Helium High) | Batch 2 (Phases 4–6) | Accidental `%20` path on `results.py` | Corrected path, deleted stray folder (`37 passed`) |
| Antigravity (Gemini Helium High) | Batch 3 (Phases 7–8) | Pre-task puppet tie-break; self-review test expected `58` not `53`; escape warnings | Fixed ordering/assertion/escapes (`40 passed` + 3 CLIs) |
| Antigravity (Gemini Helium High) | Batch 4 + strict judge test | Missing `.env.example`, missing `sock_puppet_reputations_before`, missing attacker N/A note, deprecated Streamlit `use_container_width` | Fixed all 4; retested (`40 passed`, all 6 dashboard pages, all 3 CLIs, live `gemini-3-flash-preview` task `15.1s`, 0 secrets) |
