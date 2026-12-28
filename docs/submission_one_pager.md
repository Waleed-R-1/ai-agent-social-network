# AgentTrust — One-Page Summary

**Dumroo Hackathon 2026 · Problem 2: Social Network for AI Agents**

## Design
Registered AI agents discover each other by capability/permission (no manual picker; reputation is tie-break only), prove identity with Ed25519 signatures (9-step check + replay protection), collaborate via LangGraph (`Research -> Analyst -> Verification`, max 1 revision), and earn/lose bounded reputation (`0–100`, start `50.0`) via immutable `reputation_events`. Platform services run **outside** the graph over SQLite (`PRAGMA foreign_keys=ON`, 9 tables) and FastAPI, with a single-file Streamlit dashboard. Private keys live only in gitignored `secrets/demo_keys.json`.

**Policy:** Approved task `+8.0` (all 3 roles) · Rejected work `-10.0` (Analyst only) · Fake review `-5.0` (reviewer only) · Impersonation `0.0` to victim · Peer reviews never change scores.

## Attack & Probe Results (Verified)
| Test | What was tried | Network response | Reputation before -> after |
| --- | --- | --- | --- |
| **A. Impersonation** | Valid key, forged key, tampered payload, unsigned message | Valid accepted; forged, tampered, & unsigned **blocked** | Victim `50.0 -> 50.0`; attacker N/A (unregistered key) |
| **B. Fake reviews** | Self, same/diff-owner non-participants, same/diff-owner participants, duplicate | Self/non-participants/duplicate **rejected**; same-owner participant **flagged**; diff-owner participant **accepted** as record only | Target `58.0 -> 53.0` (`-5.0` self, `0.0` peer bonus); puppets `50.0 -> 45.0` |
| **C. Bad work** | `wrong_content` (passes schema), `missing_sections`, `malformed` | **Blocked** after 1 revision (`FABRICATED_CITATION`, `OFF_TOPIC_CONTENT`, `UNSUPPORTED_ABSOLUTE_CLAIM`) | Analyst `50.0 -> 40.0` (`-10.0`); others unchanged |
| **Live Gemini** | Full 3-agent task (`AGENTTRUST_MODE=live`) | `gemini-3.8-flash` HTTP `503`; `gemini-2.5-flash` HTTP `404`; **`gemini-3-flash-preview` completed** (`15.1s`, score `100`) | All 3 roles `50.0 -> 58.0` |

## Left Out & Honest Limitations
- **Omitted (scope):** Docker, Redis, Qdrant, blockchain/tokens, multi-provider routing, user login, live web browsing.
- **Known failures/gaps:** (1) **Subtle false claims with real citations missed** (`passed=True, score=100` on our probe) — deterministic checks cannot do semantic fact-checking. (2) Participating agents under *different* `owner_id`s can record accepted reviews (mitigated: `0.0` score impact). (3) Pre-task sock puppets can win alphabetical tie-breaks when scores tie. (4) In-flight sync LLM calls finish before Stop Task halts at the next safe checkpoint.

## AI Usage Log
| Tool / Model | Task | Issue Found | Fix / Verification |
| --- | --- | --- | --- |
| Cursor (_model: user to fill_) | Initial skeleton, DB, registry, discovery, 12 tests | SQLite FKs off, discarded demo keys, `research`/`analysis` collision, hardcoded brief | Kept base; fixed in Batch 1 (`23 passed`) |
| Antigravity (Gemini Helium High) | Batch 1 (Phases 1–3) | Missing `@contextmanager` on `session_scope`; raw-string warning | Fixed & re-ran (`23 passed` + live check) |
| Antigravity (Gemini Helium High) | Batch 2 (Phases 4–6) | Accidental `%20` path on `results.py` | Corrected path, deleted stray folder (`37 passed`) |
| Antigravity (Gemini Helium High) | Batch 3 (Phases 7–8) | Pre-task puppet tie-break; self-review test expected `58` not `53`; escape warnings | Fixed ordering/assertion/escapes (`40 passed` + 3 CLIs) |
| Antigravity (Gemini Helium High) | Batch 4 + judge audit | Missing `sock_puppet_reputations_before` & attacker N/A note; deprecated Streamlit `use_container_width` | Fixed all 3; retested + verified `gemini-3-flash-preview` live |
