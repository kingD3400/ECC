"""Filesystem and database path resolution for the agent company.

Every path here mirrors a Node-side default so the Python runtime, the Node
control pane, and the Rust ``ecc-tui`` all agree on which files they are
reading. The Node equivalents live in ``scripts/lib/control-pane/state.js``
(``defaultDbPath`` / ``defaultStateDbPath``).
"""

from __future__ import annotations

import os
from pathlib import Path

#: Roster file, relative to the repo root.
ROSTER_RELATIVE_PATH = Path("config") / "agent-company.yaml"

#: JSON Schema for the roster, relative to the repo root.
ROSTER_SCHEMA_RELATIVE_PATH = Path("schemas") / "agent-company.schema.json"

#: Directory holding agent persona files, relative to the repo root.
AGENTS_RELATIVE_PATH = Path("agents")


def home_dir() -> Path:
    """Resolve the user home directory the same way the Node side does."""
    for key in ("HOME", "USERPROFILE"):
        value = os.environ.get(key)
        if value:
            return Path(value)
    return Path.home()


def repo_root() -> Path:
    """Locate the ECC repo root.

    ``ECC_ROOT`` wins when set. Otherwise walk up from this file looking for the
    roster, which only exists at the root, and fall back to the known relative
    position (``src/company/paths.py`` -> three levels up).
    """
    override = os.environ.get("ECC_ROOT")
    if override:
        return Path(override).expanduser().resolve()

    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / ROSTER_RELATIVE_PATH).is_file():
            return candidate
    return here.parents[2]


def roster_path() -> Path:
    """Path to the company roster YAML."""
    override = os.environ.get("ECC_COMPANY_ROSTER")
    if override:
        return Path(override).expanduser().resolve()
    return repo_root() / ROSTER_RELATIVE_PATH


def roster_schema_path() -> Path:
    """Path to the roster JSON Schema."""
    return repo_root() / ROSTER_SCHEMA_RELATIVE_PATH


def agents_dir() -> Path:
    """Directory containing agent persona markdown files."""
    return repo_root() / AGENTS_RELATIVE_PATH


def messages_db_path() -> Path:
    """The ecc2 session database that owns the ``messages`` table.

    Mirrors ``defaultDbPath`` in ``scripts/lib/control-pane/state.js``.
    """
    override = os.environ.get("ECC2_DB_PATH")
    if override:
        return Path(override).expanduser()
    return home_dir() / ".claude" / "ecc2.db"


def state_db_path() -> Path:
    """The ECC state store that owns the ``work_items`` table.

    Mirrors ``defaultStateDbPath`` in ``scripts/lib/control-pane/state.js``.
    """
    override = os.environ.get("ECC_STATE_DB_PATH")
    if override:
        return Path(override).expanduser()
    return home_dir() / ".claude" / "ecc" / "state.db"


def telemetry_dir() -> Path:
    """Directory for append-only company run logs."""
    override = os.environ.get("ECC_COMPANY_TELEMETRY_DIR")
    if override:
        return Path(override).expanduser()
    return home_dir() / ".claude" / "ecc" / "company" / "runs"
