"""The core of the Brain Memory store (#111): Markdown files under one folder, with a version per file.

Built first for the skill memory (#106, folder skills/); #111 adds the other folders, the journal, the history and
the tools for every client, on this same core. Rules:

- Paths are relative, only letters, digits, "-", "_" and "/", and end in ".md"; ".." and absolute paths are refused.
- At most MAX_BYTES per file (UTF-8).
- The version of a file is the first 12 hex characters of SHA-256 over its content. Every change names the version it
  read (if_version); "new" creates a file that must not exist yet. A wrong version writes nothing: Conflict carries
  the current content and version, so the client merges and tries again.
- Writes are atomic (a temporary file, then rename) with a lock per file.
- Every read and write of a file goes through _load and _save, so that #114 can encrypt them in one place.

Where: /data/memory in the add-on (BRAINCALL_DATA_DIR, part of the add-on's backup, not reachable through Samba or
the file editor), next to the logs otherwise (config.data_dir)."""
import hashlib
import logging
import os
import re
import threading
from pathlib import Path

log = logging.getLogger("brainmemory")

MAX_BYTES = 48 * 1024
NEW = "new"
_PATH = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.md")


def version(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]


def check_path(path: str) -> str:
    """The path as stored ("skills/heizung-an.md"); ValueError says what is wrong with it."""
    p = str(path or "").strip().replace("\\", "/")
    if not p or p.startswith("/") or ".." in p.split("/") or re.match(r"[A-Za-z]:", p):
        raise ValueError(f"path {path!r} is not allowed (relative paths only, no ..)")
    if not _PATH.fullmatch(p):
        raise ValueError(f"path {path!r} is not allowed (letters, digits, -, _ and /, ending in .md)")
    return p


class Conflict(Exception):
    """A change named a version that is not the current one: nothing was written."""

    def __init__(self, path: str, current: str | None, content: str | None):
        self.path, self.current, self.content = path, current, content
        super().__init__(f"{path}: the version is {current or 'missing'}, read it again")


class Store:
    """The files under root. read() and list() never raise for a missing folder; write() creates it."""

    def __init__(self, root):
        self.root = Path(root)
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def _lock(self, path: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(path, threading.Lock())

    def _file(self, path: str) -> Path:
        return self.root / check_path(path)

    # the one place that reads and writes the bytes of a file (encryption: #114)
    def _load(self, file: Path) -> str:
        return file.read_bytes().decode("utf-8")

    def _save(self, file: Path, content: str):
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_name(f".{file.name}.{threading.get_ident()}.tmp")
        tmp.write_bytes(content.encode("utf-8"))
        os.replace(tmp, file)

    def read(self, path: str) -> tuple[str, str] | None:
        """(content, version), None if the file does not exist."""
        file = self._file(path)
        try:
            content = self._load(file)
        except FileNotFoundError:
            return None
        return content, version(content)

    def list(self, prefix: str = "") -> list[str]:
        """The paths of all files below prefix ("skills/"), sorted."""
        base = self.root / prefix.strip("/") if prefix.strip("/") else self.root
        if not base.is_dir():
            return []
        out = []
        for file in base.rglob("*.md"):
            rel = file.relative_to(self.root).as_posix()
            if _PATH.fullmatch(rel):
                out.append(rel)
        return sorted(out)

    def write(self, path: str, content: str, if_version: str) -> str:
        """Creates (if_version "new") or replaces a file; returns the new version. Conflict if if_version is not the
        current version; ValueError for a wrong path or a file that is too large."""
        path = check_path(path)
        if len(content.encode("utf-8")) > MAX_BYTES:
            raise ValueError(f"{path} would have {len(content.encode('utf-8'))} bytes, at most {MAX_BYTES}")
        with self._lock(path):
            current = self.read(path)
            if (if_version == NEW) != (current is None) or (current is not None and current[1] != if_version):
                raise Conflict(path, current[1] if current else None, current[0] if current else None)
            self._save(self._file(path), content)
            return version(content)

    def delete(self, path: str, if_version: str):
        path = check_path(path)
        with self._lock(path):
            current = self.read(path)
            if current is None or current[1] != if_version:
                raise Conflict(path, current[1] if current else None, current[0] if current else None)
            self._file(path).unlink()
