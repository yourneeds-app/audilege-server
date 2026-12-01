"""Build an Audilege offline dictionary from an upstream wty Yomitan ZIP.

Usage: python tools/build_dictionary.py wty-de-de.zip web/de-de.ald
Distribute the resulting file unchanged in the server and Android assets.
See THIRD_PARTY.md for the source and license.
"""
import argparse
import gzip
import json
from pathlib import Path
import struct
import unicodedata
from zipfile import ZipFile
from zlib import crc32


def gloss_text(item):
    if isinstance(item, str):
        return item
    if isinstance(item, list):
        return "".join(map(gloss_text, item))
    if not isinstance(item, dict) or item.get("tag") == "details" or item.get("data", {}).get("content") == "tags":
        return ""
    return gloss_text(item.get("content", ""))


def glosses(node):
    if isinstance(node, dict):
        if node.get("data", {}).get("content") == "glosses":
            for item in node.get("content", []):
                text = " ".join(gloss_text(item).split())
                if text:
                    yield text
        else:
            yield from glosses(node.get("content"))
    elif isinstance(node, list):
        for item in node:
            yield from glosses(item)


def build(source, destination):
    buckets = [{} for _ in range(256)]
    with ZipFile(source) as archive:
        for bank in archive.namelist():
            if not bank.startswith("term_bank_") or not bank.endswith(".json"):
                continue
            for head, _, _, _, _, senses, *_ in json.loads(archive.read(bank)):
                head = unicodedata.normalize("NFC", head)
                key = head.lower()
                bucket = buckets[crc32(key.encode()) % 256]
                definitions, forms = bucket.setdefault(head, ([], []))
                for sense in senses:
                    if isinstance(sense, list) and sense and isinstance(sense[0], str):
                        if sense[0] != head and sense[0] not in forms:
                            forms.append(sense[0])
                    else:
                        for text in ([sense] if isinstance(sense, str) else glosses(sense)):
                            if text not in definitions:
                                definitions.append(text)
                if not definitions and not forms:
                    del bucket[head]
    blocks = [gzip.compress(json.dumps(b, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(),
                            compresslevel=7, mtime=0) for b in buckets]
    offsets = [4 + 257 * 4]
    for block in blocks:
        offsets.append(offsets[-1] + len(block))
    destination.parent.mkdir(exist_ok=True, parents=True)
    with destination.open("wb") as stream:
        stream.write(b"ALD1" + struct.pack(">257I", *offsets))
        for block in blocks:
            stream.write(block)
    print(destination, sum(map(len, buckets)), "headwords and inflections", offsets[-1], "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.archive, args.output)
