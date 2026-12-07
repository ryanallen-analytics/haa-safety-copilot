"""Manifest of the raw corpus: where each file came from, when, and its checksum.

The files live in data/raw/ (gitignored). The manifest (data/manifest.yaml) is
committed, so anyone can check their copy or re-download what has a URL.
"""

import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Self

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from haa_safety_copilot.aviation_weather import USER_AGENT

DOWNLOAD_TIMEOUT_S = 60.0
HEADER = (
    "# Raw corpus manifest: where each file in data/raw/ came from, when, and its\n"
    "# SHA-256. data/raw/ is gitignored; this file is committed.\n"
    "#   Check:  uv run python scripts/manifest.py check\n"
    "#   Record: uv run python scripts/manifest.py record\n"
    "#   Fetch:  uv run python scripts/manifest.py fetch"
    "  (re-downloads missing files that have a url)\n"
)


class ManifestError(Exception):
    """The manifest is missing, malformed, or has an invalid entry."""


class Entry(BaseModel):
    """One raw file: its path, its source, and how to get it again."""

    model_config = ConfigDict(extra="forbid")

    path: str
    source: str
    url: str | None = None
    query: str | None = None
    retrieved: date
    sha256: str | None = None
    size_bytes: int | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def needs_url_or_query(self) -> Self:
        if not self.url and not self.query:
            raise ValueError(f"{self.path}: give a url or a query")
        return self


@dataclass(frozen=True)
class FileStatus:
    """Result of checking or fetching one file."""

    path: str
    state: str  # ok, missing, unrecorded, changed, failed, manual
    detail: str = ""


def sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load_manifest(path: Path) -> list[Entry]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as err:
        raise ManifestError(f"no manifest at {path}") from err
    except yaml.YAMLError as err:
        raise ManifestError(f"{path} is not valid YAML: {err}") from err
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        raise ManifestError(f"{path} needs a top-level 'files' list")
    try:
        entries = [Entry.model_validate(item) for item in data["files"]]
    except ValidationError as err:
        raise ManifestError(f"invalid entry in {path}: {err}") from err
    seen: set[str] = set()
    for entry in entries:
        if entry.path in seen:
            raise ManifestError(f"{entry.path} is listed twice")
        seen.add(entry.path)
    return entries


def save_manifest(entries: list[Entry], path: Path) -> None:
    data = {"files": [entry.model_dump(exclude_none=True) for entry in entries]}
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
    path.write_text(HEADER + body, encoding="utf-8", newline="\n")


def check_entry(entry: Entry, root: Path) -> FileStatus:
    file = root / entry.path
    if not file.is_file():
        return FileStatus(entry.path, "missing")
    if entry.sha256 is None:
        return FileStatus(entry.path, "unrecorded", "run record to add its checksum")
    actual = sha256_file(file)
    if actual != entry.sha256:
        detail = f"recorded {entry.sha256[:12]}..., on disk {actual[:12]}..."
        return FileStatus(entry.path, "changed", detail)
    return FileStatus(entry.path, "ok")


def record_checksums(
    entries: list[Entry], root: Path, overwrite: bool = False
) -> list[str]:
    """Fill in sha256 and size for files on disk; return the paths updated."""
    updated = []
    for entry in entries:
        file = root / entry.path
        if not file.is_file() or (entry.sha256 and not overwrite):
            continue
        entry.sha256 = sha256_file(file)
        entry.size_bytes = file.stat().st_size
        updated.append(entry.path)
    return updated


def download(entry: Entry, root: Path, client: httpx.Client) -> FileStatus:
    """Download one entry's url to its path, then verify the checksum."""
    if not entry.url:
        raise ValueError(f"{entry.path} has no url")
    try:
        response = client.get(
            entry.url,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
            timeout=DOWNLOAD_TIMEOUT_S,
        )
        response.raise_for_status()
    except httpx.HTTPError as err:
        return FileStatus(entry.path, "failed", f"{type(err).__name__}: {err}")
    file = root / entry.path
    file.parent.mkdir(parents=True, exist_ok=True)
    partial = file.with_name(file.name + ".part")
    partial.write_bytes(response.content)
    partial.replace(file)
    return check_entry(entry, root)


def fetch_missing(
    entries: list[Entry], root: Path, client: httpx.Client | None = None
) -> list[FileStatus]:
    """Re-download missing files that have a url; flag manual ones."""
    missing = [entry for entry in entries if not (root / entry.path).is_file()]
    if not missing:
        return []
    if client is None:
        with httpx.Client() as own_client:
            return fetch_missing(missing, root, own_client)
    statuses = []
    for entry in missing:
        if entry.url:
            statuses.append(download(entry, root, client))
        else:
            detail = f"no url; re-run the query in {entry.query}"
            statuses.append(FileStatus(entry.path, "manual", detail))
    return statuses
