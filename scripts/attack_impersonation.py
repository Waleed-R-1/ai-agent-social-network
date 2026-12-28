r"""One-command Attack A demo: Impersonation.

Usage:
    .\.venv\Scripts\python.exe scripts\attack_impersonation.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agenttrust.app.config import get_settings
from agenttrust.app.database.session import init_db, make_engine, make_session_factory, session_scope
from agenttrust.app.security.impersonation import run_impersonation_attack


def main() -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        init_db(engine)
        factory = make_session_factory(engine)
        with session_scope(factory) as session:
            report = run_impersonation_attack(session)
        print(json.dumps(report, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
