"""The persistent marker that makes "the locked test split is opened once" survive a restart.

``LockedTestSplit.open()`` refuses a second call on the same object, but that state lives
in memory: a second process, a restart or another clone starts afresh. The T70 procedure
(#136) adds a file marker, written before any test row is released:

- ``os.open(path, O_CREAT | O_EXCL | O_WRONLY)``: atomic on Windows and Linux; when two
  processes race, exactly one creates the file and the other gets ``FileExistsError``;
- the payload is written and fsynced before the caller opens the split, so a failure
  after the marker counts as an opening (the safe direction);
- a second attempt raises ``ContractError`` naming the existing marker and its time;
- the synthetic fixture is exempt and refused here: the marker is for real data only;
- ``marker_on_remote`` checks ``origin/main`` too, so a marker committed from another
  clone also blocks the opening.

The frozen interface 1 (``LockedTestSplit``) is not changed.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)
SCHEMA_VERSION = 1
MARKER_PATH = Path("reports") / "t70" / "test-split-opened.json"
REAL_DATASETS = frozenset({"criteo", "hillstrom"})


def read_marker(path: Path) -> dict[str, Any] | None:
    """The marker's payload, or None when there is no marker."""
    if not path.exists():
        return None
    return dict(json.loads(path.read_text(encoding="utf-8")))


def acquire(path: Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Create the marker atomically, or refuse because the split was already opened.

    This is the burn point: once it returns, the opening has happened, whatever
    follows. Call it immediately before ``LockedTestSplit.open``.
    """
    dataset = payload.get("dataset")
    if dataset not in REAL_DATASETS:
        raise ContractError(
            f"The opening marker is for the real datasets {sorted(REAL_DATASETS)}, "
            f"not {dataset!r}; the synthetic fixture is opened freely by tests."
        )
    record = {
        "schema_version": SCHEMA_VERSION,
        **payload,
        "hostname": socket.gethostname(),
        "pid": os.getpid(),
        "opened_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as error:
        try:
            existing = read_marker(path) or {}
        except (OSError, ValueError) as unreadable:
            # Another process may have created the marker and not written it yet (or
            # it is damaged). The split is opened either way; only the details are lost.
            # ValueError covers JSONDecodeError and UnicodeDecodeError.
            raise ContractError(
                f"The locked test split was already opened: {path} exists but could "
                f"not be read ({type(unreadable).__name__}). It is opened once; "
                "nothing was released."
            ) from error
        raise ContractError(
            f"The locked test split was already opened: {path} exists "
            f"(opened {existing.get('opened_at_utc', 'at an unknown time')}, "
            f"reason {existing.get('reason', 'unknown')!r}). It is opened once; "
            "nothing was released."
        ) from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    logger.warning("Opening marker written: %s", path)
    return record


def marker_on_remote(
    repo: Path, path: Path = MARKER_PATH, ref: str = "origin/main"
) -> bool:
    """Whether the marker is committed on ``ref`` (after ``git fetch``)."""
    fetch = subprocess.run(
        ["git", "fetch", "--quiet", "origin"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if fetch.returncode != 0:
        raise ContractError(
            f"git fetch failed, so the remote marker cannot be checked: {fetch.stderr}"
        )
    show = subprocess.run(
        ["git", "cat-file", "-e", f"{ref}:{path.as_posix()}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return show.returncode == 0
