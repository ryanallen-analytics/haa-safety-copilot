import hashlib
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from haa_safety_copilot.corpus import (
    Entry,
    ManifestError,
    check_entry,
    fetch_missing,
    load_manifest,
    record_checksums,
    save_manifest,
    sha256_file,
)

REPO_MANIFEST = Path(__file__).resolve().parent.parent / "data" / "manifest.yaml"
CONTENT = b"%PDF-1.7 test file\n"
CONTENT_SHA = hashlib.sha256(CONTENT).hexdigest()


def make_entry(**overrides) -> Entry:
    fields = {
        "path": "data/raw/faa/test.pdf",
        "source": "FAA",
        "url": "https://example.gov/test.pdf",
        "retrieved": "2026-12-02",
    }
    fields.update(overrides)
    return Entry.model_validate(fields)


def manual_entry() -> Entry:
    return make_entry(
        path="data/raw/ntsb/export.json", url=None, query="data/queries/q.md"
    )


def write(root: Path, entry: Entry, content: bytes = CONTENT) -> None:
    file = root / entry.path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)


def mock_client(status=200, content=CONTENT, seen=None) -> httpx.Client:
    def handler(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, content=content)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_sha256_file_matches_hashlib(tmp_path):
    file = tmp_path / "file.bin"
    file.write_bytes(CONTENT)
    assert sha256_file(file) == CONTENT_SHA


def test_entry_needs_url_or_query():
    with pytest.raises(ValidationError, match="give a url or a query"):
        make_entry(url=None)


def test_save_then_load_round_trips(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    entries = [make_entry(sha256=CONTENT_SHA, size_bytes=len(CONTENT)), manual_entry()]
    save_manifest(entries, manifest)
    assert load_manifest(manifest) == entries
    text = manifest.read_text(encoding="utf-8")
    assert text.startswith("# Raw corpus manifest")
    assert "retrieved: 2026-12-02" in text


@pytest.mark.parametrize(
    "text, message",
    [
        ("files: [", "not valid YAML"),
        ("other: []", "top-level 'files' list"),
        (
            "files:\n- {path: a, source: s, retrieved: 2026-12-02, url: u, sha: x}\n",
            "Extra inputs",
        ),
        (
            "files:\n"
            "- {path: a, source: s, retrieved: 2026-12-02, url: u}\n"
            "- {path: a, source: s, retrieved: 2026-12-02, url: u}\n",
            "listed twice",
        ),
    ],
)
def test_load_manifest_rejects_bad_files(tmp_path, text, message):
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(ManifestError, match=message):
        load_manifest(manifest)


def test_load_manifest_missing_file(tmp_path):
    with pytest.raises(ManifestError, match="no manifest"):
        load_manifest(tmp_path / "missing.yaml")


def test_check_entry_states(tmp_path):
    entry = make_entry()
    assert check_entry(entry, tmp_path).state == "missing"
    write(tmp_path, entry)
    assert check_entry(entry, tmp_path).state == "unrecorded"
    entry.sha256 = CONTENT_SHA
    assert check_entry(entry, tmp_path).state == "ok"
    write(tmp_path, entry, b"different bytes")
    status = check_entry(entry, tmp_path)
    assert status.state == "changed"
    assert CONTENT_SHA[:12] in status.detail


def test_record_checksums_fills_in_files_on_disk(tmp_path):
    present = make_entry()
    absent = make_entry(path="data/raw/faa/absent.pdf")
    write(tmp_path, present)
    assert record_checksums([present, absent], tmp_path) == [present.path]
    assert present.sha256 == CONTENT_SHA
    assert present.size_bytes == len(CONTENT)
    assert absent.sha256 is None


def test_record_checksums_keeps_existing_unless_overwrite(tmp_path):
    entry = make_entry(sha256="0" * 64)
    write(tmp_path, entry)
    assert record_checksums([entry], tmp_path) == []
    assert entry.sha256 == "0" * 64
    assert record_checksums([entry], tmp_path, overwrite=True) == [entry.path]
    assert entry.sha256 == CONTENT_SHA


def test_fetch_missing_downloads_and_verifies(tmp_path):
    entry = make_entry(sha256=CONTENT_SHA)
    seen = []
    statuses = fetch_missing([entry], tmp_path, client=mock_client(seen=seen))
    assert [status.state for status in statuses] == ["ok"]
    assert (tmp_path / entry.path).read_bytes() == CONTENT
    assert str(seen[0].url) == entry.url
    assert seen[0].headers["User-Agent"].startswith("haa-safety-copilot/")
    assert not list((tmp_path / "data/raw/faa").glob("*.part"))


def test_fetch_missing_reports_changed_content(tmp_path):
    entry = make_entry(sha256="0" * 64)
    statuses = fetch_missing([entry], tmp_path, client=mock_client())
    assert statuses[0].state == "changed"


def test_fetch_missing_http_error_writes_nothing(tmp_path):
    entry = make_entry(sha256=CONTENT_SHA)
    statuses = fetch_missing([entry], tmp_path, client=mock_client(status=403))
    assert statuses[0].state == "failed"
    assert "403" in statuses[0].detail
    assert not (tmp_path / entry.path).exists()


def test_fetch_missing_skips_present_files_and_flags_manual(tmp_path):
    present = make_entry()
    write(tmp_path, present)
    manual = manual_entry()
    seen = []
    statuses = fetch_missing([present, manual], tmp_path, client=mock_client(seen=seen))
    assert [(status.path, status.state) for status in statuses] == [
        (manual.path, "manual")
    ]
    assert "data/queries/q.md" in statuses[0].detail
    assert seen == []


def test_committed_manifest_is_valid_and_recorded():
    entries = load_manifest(REPO_MANIFEST)
    assert entries
    assert all(entry.sha256 for entry in entries)
    repo_root = REPO_MANIFEST.parent.parent
    assert all((repo_root / entry.query).is_file() for entry in entries if entry.query)
