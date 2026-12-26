"""Guards for design D7: no engine-specific SQL; DB URL comes only from config."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN = list((ROOT / "src" / "openspec_ui").rglob("*.py"))

FORBIDDEN = [r"\bPRAGMA\b", r"\bAUTOINCREMENT\b", r"(?<!\.)\bsqlite3\b", r"sqlite_master", r"sqlalchemy\.dialects", r"\.text\("]


# The one file that opens the connection may set SQLite's lock wait and journal mode (database-access).
CONNECTION_SETUP = ROOT / "src" / "openspec_ui" / "db" / "session.py"
ALLOWED_IN_SETUP = {r"\bPRAGMA\b"}


def test_no_engine_specific_sql():
    hits = []
    for f in SCAN:
        text = f.read_text()
        for pat in FORBIDDEN:
            if f == CONNECTION_SETUP and pat in ALLOWED_IN_SETUP:
                continue
            if re.search(pat, text):
                hits.append((f.name, pat))
    assert not hits, hits


def test_database_url_literal_only_in_config():
    hits = [f.name for f in SCAN if re.search(r"sqlite:/|postgres(ql)?:/", f.read_text())]
    assert hits == ["config.py"], hits


def test_engine_created_from_settings_only():
    creators = [f.name for f in SCAN if "create_engine(" in f.read_text()]
    # session.py (settings.database_url), migrate.py (the schema check, same URL) and migrations/env.py (config-derived URL)
    assert sorted(creators) == ["env.py", "migrate.py", "session.py"], creators
