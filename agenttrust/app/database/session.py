"""Engine and session construction. Tables are created on startup."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from agenttrust.app.database.models import EXPECTED_TABLES, Base


def make_engine(database_url: str) -> Engine:
    connect_args: dict[str, object] = {}
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        connect_args["check_same_thread"] = False
    engine = create_engine(database_url, connect_args=connect_args)
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    _ensure_sqlite_columns(engine)


def _ensure_sqlite_columns(engine: Engine) -> None:
    """Add new nullable/defaulted columns when opening an older local SQLite DB."""
    if engine.dialect.name != "sqlite":
        return
    migrations = {
        "agent_messages": [
            ("nonce", "VARCHAR(64) NOT NULL DEFAULT ''"),
            ("message_timestamp", "VARCHAR(64) NOT NULL DEFAULT ''"),
            ("validation_reason", "TEXT NOT NULL DEFAULT ''"),
        ],
    }
    with engine.begin() as connection:
        for table, columns in migrations.items():
            existing = {
                row[1]
                for row in connection.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            for col_name, col_def in columns:
                if col_name not in existing:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def database_status(engine: Engine) -> dict[str, object]:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        rows = connection.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
        ).fetchall()
    present = sorted(row[0] for row in rows)
    missing = [name for name in EXPECTED_TABLES if name not in present]
    return {
        "database": "ok" if not missing else "missing_tables",
        "tables": present,
        "missing_tables": missing,
    }
