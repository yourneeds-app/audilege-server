"""Local, indexed Wiktionary lookup; reads only the compressed block for a word."""
from functools import lru_cache
import gzip
import json
import struct
import unicodedata
from zlib import crc32

LANGUAGES = {"de-de", "en-de", "de-en"}


@lru_cache(maxsize=12)
def _block(file, number):
    with file.open("rb") as stream:
        if stream.read(4) != b"ALD1":
            raise ValueError("Invalid dictionary")
        stream.seek(4 + number * 4)
        start, end = struct.unpack(">II", stream.read(8))
        stream.seek(start)
        grouped = {}
        for head, values in json.loads(gzip.decompress(stream.read(end - start))).items():
            grouped.setdefault(head.lower(), []).append((head, *values))
        return grouped


def lookup(folder, language, word):
    if language not in LANGUAGES or not isinstance(word, str) or not 0 < len(word) <= 160:
        raise ValueError("Ungültige Wörterbuchanfrage.")
    word = unicodedata.normalize("NFC", word.strip())
    file = folder / (language + ".ald")
    pending = [word]
    visited = set()
    entries = []
    while pending and len(visited) < 12:
        query = pending.pop(0)
        if query in visited:
            continue
        visited.add(query)
        key = query.lower()
        block = _block(file, crc32(key.encode()) % 256)
        matches = block.get(key, [])
        for head, definitions, lemmas in [row for row in matches if row[0] == query] or matches:
            if definitions:
                entries.append({"head": head, "senses": definitions[:12]})
            pending.extend(lemmas)
    return {"entries": entries}
