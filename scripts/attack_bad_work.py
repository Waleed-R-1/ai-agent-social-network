r"""One-command Attack C demo: Bad work (default: wrong_content passing schema).

Usage:
    .\.venv\Scripts\python.exe scripts\attack_bad_work.py
    .\.venv\Scripts\python.exe scripts\attack_bad_work.py --mode missing_sections
    .\.venv\Scripts\python.exe scripts\attack_bad_work.py --mode malformed
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agenttrust.app.config import get_settings
from agenttrust.app.database.session import init_db, make_engine, make_session_factory
from agenttrust.app.security.bad_work import run_bad_work_attack


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Attack C (Bad Work) simulation.")
    parser.add_argument(
        "--mode",
        choices=("wrong_content", "missing_sections", "malformed"),
        default="wrong_content",
    )
    args = parser.parse_args()
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        init_db(engine)
        factory = make_session_factory(engine)
        report = run_bad_work_attack(factory, settings, mode=args.mode)
        print(json.dumps(report, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
