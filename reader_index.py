"""Persist the JSON representations used by the web reader beside each edition's index."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile
from threading import Lock
import zipfile


_FORMAT = "reader-v1"
_locks = [Lock() for _ in range(32)]


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def revision(folder, file_id, cover):
    stat = (folder / "index.json").stat()
    return hashlib.sha256(json_bytes([_FORMAT, file_id, cover, stat.st_mtime_ns, stat.st_size])).hexdigest()


def _representations(data, file_id, cover, rev):
    metadata = {k: v for k, v in data.items() if k not in ("files", "sections")}
    metadata.update(fileId=file_id, cover=cover)
    sections = data["sections"]
    summaries = []
    last_use = {}
    for i, section in enumerate(sections):
        cues = section["cues"]
        summaries.append({
            "path": section["path"], "name": section["name"], "wordTiming": section.get("wordTiming", False),
            "cueCount": len(cues), "duration": sum(c["end"] - c["begin"] for c in cues),
        })
        for j, cue in enumerate(cues):
            last_use[cue["path"]] = (i, j)
    final = [[] for _ in sections]
    for i, j in last_use.values():
        final[i].append(j)
    yield "manifest", metadata | {"revision": rev, "sections": summaries}
    for i, section in enumerate(sections):
        yield str(i), section | {"finalAudioCues": sorted(final[i])}
    yield "full", metadata | {"sections": sections}


def _archive(folder, rev):
    return folder / f"{_FORMAT}-{rev}.zip"


def prepare(folder, file_id, cover, rev, data=None, *, repair=False):
    """Produce complete gzip members with one atomic publication, including on upgrade."""
    cache = _archive(folder, rev)
    with _locks[hash(folder) % len(_locks)]:
        if cache.is_file() and not repair:
            return
        if data is None:
            data = json.loads((folder / "index.json").read_bytes())
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".reader-", suffix=".tmp", delete=False) as tmp:
            staging = Path(tmp.name)
        try:
            # Members already have HTTP content encoding; ZIP_STORED avoids compressing twice.
            with zipfile.ZipFile(staging, "w", compression=zipfile.ZIP_STORED) as bundle:
                for name, value in _representations(data, file_id, cover, rev):
                    bundle.writestr(name, gzip.compress(json_bytes(value), compresslevel=3, mtime=0))
            os.replace(staging, cache)
        finally:
            staging.unlink(missing_ok=True)
        for old in folder.glob(f"{_FORMAT}-*.zip"):
            if old != cache:
                try:
                    old.unlink()
                except OSError:
                    pass  # An in-flight response or backup may still hold the previous generation.


def payload(folder, file_id, cover, rev, name, compressed):
    cache = _archive(folder, rev)
    try:
        if not cache.is_file():
            prepare(folder, file_id, cover, rev)
        try:
            with zipfile.ZipFile(cache) as bundle:
                wire = bundle.read(name)
        except zipfile.BadZipFile:
            prepare(folder, file_id, cover, rev, repair=True)
            with zipfile.ZipFile(cache) as bundle:
                wire = bundle.read(name)
    except OSError:
        # A read-only data directory or full disk must still allow opening an existing edition.
        data = json.loads((folder / "index.json").read_bytes())
        for entry, value in _representations(data, file_id, cover, rev):
            if entry == name:
                raw = json_bytes(value)
                return gzip.compress(raw, compresslevel=3, mtime=0) if compressed else raw
        raise KeyError("Abschnitt unbekannt.")
    return wire if compressed else gzip.decompress(wire)
