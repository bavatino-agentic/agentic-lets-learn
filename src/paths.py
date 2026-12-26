"""Runtime path resolution for source checkouts and packaged (PyInstaller) builds.

* BUNDLE_DIR - read-only application files (code, assets, seed data).
* APP_HOME   - writable per-user location (.env, databases, index, logs).

From source both are the project root, so development behaviour is unchanged.
Set LETSLEARN_HOME to override the writable location.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "Lets Learn"
APP_VERSION = "1.3.3"
FROZEN = bool(getattr(sys, "frozen", False))

BUNDLE_DIR = (
    Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    if FROZEN
    else Path(__file__).resolve().parents[1]
)


def _user_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_NAME


def _resolve_home() -> Path:
    override = os.environ.get("LETSLEARN_HOME")
    if override:
        return Path(override).expanduser()
    return _user_dir() if FROZEN else BUNDLE_DIR


APP_HOME = _resolve_home()
DATA_DIR = APP_HOME / "data"
ENV_FILE = APP_HOME / ".env"
LOG_DIR = APP_HOME / "logs" if FROZEN else APP_HOME


def seed_user_data() -> None:
    """Create writable folders and copy bundled seed data on first run / upgrade."""
    APP_HOME.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if APP_HOME == BUNDLE_DIR or os.environ.get("LETSLEARN_SEEDED") == "1":
        return
    os.environ["LETSLEARN_SEEDED"] = "1"  # child processes inherit this and skip re-seeding

    src_data = BUNDLE_DIR / "data"
    marker = APP_HOME / ".data_version"
    upgraded = not marker.exists() or marker.read_text().strip() != APP_VERSION

    legacy_records = DATA_DIR / "dataset" / "record"
    records = DATA_DIR / "dataset" / "records"
    if legacy_records.exists() and not records.exists():
        legacy_records.rename(records)

    for rel in ("dataset", "prompts"):
        src, dst = src_data / rel, DATA_DIR / rel
        if src.exists() and upgraded and dst.exists():
            # drop bundled content removed in this version (keep user-approved uploads in records/)
            for child in dst.iterdir():
                if child.name != "records" and not (src / child.name).exists():
                    shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
                elif child.is_dir() and child.name != "records":
                    shutil.rmtree(child, ignore_errors=True)
        if src.exists() and (upgraded or not dst.exists()):
            # never overwrite user-approved uploads in dataset/records
            shutil.copytree(src, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns("records"))
    records.mkdir(parents=True, exist_ok=True)
    if upgraded:
        marker.write_text(APP_VERSION)
