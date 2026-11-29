from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import BASE_DIR, get_settings

settings = get_settings()
db_url = settings.database_url

if db_url.startswith("sqlite:///"):
    raw_path = db_url.replace("sqlite:///", "", 1)
    if raw_path != ":memory:":
        db_path = BASE_DIR / raw_path[2:] if raw_path.startswith("./") else Path(raw_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_url = f"sqlite:///{db_path.as_posix()}"

connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
engine = create_engine(db_url, connect_args=connect_args, future=True, pool_pre_ping=True)

if db_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# Lightweight additive migrations so databases created by earlier versions keep working.
_ADDITIVE_COLUMNS = {
    "experiments": {"notes": "TEXT NOT NULL DEFAULT ''"},
    "spend_adjustments": {
        "delta_identified": "INTEGER NOT NULL DEFAULT 0",
        "delta_registrations": "INTEGER NOT NULL DEFAULT 0",
        "delta_confirmed": "INTEGER NOT NULL DEFAULT 0",
        "delta_attendees": "INTEGER NOT NULL DEFAULT 0",
    },
    "campaign_records": {
        "lever_show_up_pp": "FLOAT NOT NULL DEFAULT 0",
        "lever_recovered": "INTEGER NOT NULL DEFAULT 0",
        "lever_existing_unreg": "INTEGER NOT NULL DEFAULT 0",
        "lever_new_leads": "INTEGER NOT NULL DEFAULT 0",
    },
}


def run_additive_migrations() -> None:
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    with engine.begin() as conn:
        for table, cols in _ADDITIVE_COLUMNS.items():
            if table not in tables:
                continue
            existing = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
