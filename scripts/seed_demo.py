r"""Seed the three legitimate demo agents and save their private keys outside git.

Usage:
    .\.venv\Scripts\python.exe scripts\seed_demo.py
    .\.venv\Scripts\python.exe scripts\seed_demo.py --reset

Private keys are written ONLY to secrets/demo_keys.json (gitignored).
The SQLite database stores only public keys.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agenttrust.app.config import PROJECT_ROOT, get_settings
from agenttrust.app.database.models import Base
from agenttrust.app.database.session import init_db, make_engine, make_session_factory, session_scope
from agenttrust.app.identity.registry import list_agents, register_agent
from agenttrust.app.schemas.agents import RegisterAgentRequest

KEYS_FILE = PROJECT_ROOT / "secrets" / "demo_keys.json"

DEMO_AGENTS = [
    (
        "research",
        RegisterAgentRequest(
            name="Research Agent",
            description="Finds structured findings and labelled evidence sources.",
            owner_display_name="Ada Owner",
            capabilities=["research", "retrieval", "evidence_collection"],
            permissions=["read_sources", "sign_messages"],
        ),
    ),
    (
        "analysis",
        RegisterAgentRequest(
            name="Analyst Agent",
            description="Synthesizes research findings into a structured brief.",
            owner_display_name="Grace Owner",
            capabilities=["analysis", "synthesis", "report_writing"],
            permissions=["write_report", "sign_messages"],
        ),
    ),
    (
        "verification",
        RegisterAgentRequest(
            name="Verification Agent",
            description="Independently validates completeness, schema, and evidence support.",
            owner_display_name="Lin Owner",
            capabilities=["quality_check", "schema_validation", "evidence_check"],
            permissions=["submit_verification", "sign_messages"],
        ),
    ),
]


def seed_demo(*, reset: bool = False) -> dict[str, dict[str, str]]:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        if reset:
            Base.metadata.drop_all(engine)
        init_db(engine)
        factory = make_session_factory(engine)
        with session_scope(factory) as session:
            existing = list_agents(session)
            if existing and not reset:
                print(
                    f"Database already has {len(existing)} agent(s). "
                    "Pass --reset to wipe and re-seed with fresh local keys."
                )
                return {}

            saved_keys: dict[str, dict[str, str]] = {}
            for role, req in DEMO_AGENTS:
                created = register_agent(session, req)
                saved_keys[role] = {
                    "agent_id": created.agent_id,
                    "name": created.name,
                    "owner_id": created.owner_id,
                    "private_key": created.private_key,
                }
                print(f"Registered {created.name}: {created.agent_id} (owner: {created.owner_id})")

        KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
        KEYS_FILE.write_text(json.dumps(saved_keys, indent=2), encoding="utf-8")
        print(f"Saved local demo private keys to {KEYS_FILE} (gitignored; values not printed).")
        return saved_keys
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed AgentTrust demo agents.")
    parser.add_argument("--reset", action="store_true", help="Drop and recreate all tables before seeding.")
    args = parser.parse_args()
    seed_demo(reset=args.reset)


if __name__ == "__main__":
    main()
