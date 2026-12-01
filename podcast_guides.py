"""Publisher-supplied chapter outlines and transcripts for podcast episodes."""
import hashlib
import http.client
from html.parser import HTMLParser
import ipaddress
import json
import math
import re
import socket
from time import monotonic, time
from urllib.parse import urljoin, urlsplit, urlunsplit

LIMIT = 2 * 1024 * 1024
MAX_ROWS = 12000
NAMESPACES = {"https://podcastindex.org/namespace/1.0", "https://github.com/Podcastindex-org/podcast-namespace/blob/main/docs/1.0.md"}
TRANSCRIPT_TYPES = ("text/vtt", "application/srt", "application/x-subrip", "application/json", "text/plain", "text/html")
EMPTY = {"chapters": [], "transcript": [], "language": ""}


def sources(item, base, language):
    candidates = []
    chapters = None
    for node in item:
        ns, _, tag = node.tag.rpartition("}")
        if ns.lstrip("{").rstrip("/") not in NAMESPACES or tag not in ("chapters", "transcript"):
            continue
        href = node.get("url", "").strip()
        if not href or len(href) > 4000:
            continue
        try:
            link = urljoin(base, href)
            origin(link)
        except ValueError:
            continue
        kind = node.get("type", "").split(";")[0].lower().strip()
        if tag == "chapters":
            if not chapters and kind in ("application/json", "application/json+chapters"):
                chapters = link
        elif kind in TRANSCRIPT_TYPES and len(candidates) < 12:
            lang = node.get("language", "")[:35]
            preferred = not language or lang.lower().split("-")[0] == language.lower().split("-")[0]
            candidates.append((not preferred, TRANSCRIPT_TYPES.index(kind), link, kind, lang))
    return {"chapters": chapters, "transcripts": [row[2:] for row in sorted(candidates)[:3]]}


def origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("Invalid resource address")
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def fetch_resource(feed, url):
    """Same-origin LAN feeds work; every off-origin connection uses a validated public IP."""
    deadline = monotonic() + 16
    for _ in range(5):
        scheme, host, port = origin(url)
        addresses = list(dict.fromkeys(row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
        if origin(feed) != (scheme, host, port):
            addresses = [addr for addr in addresses if ipaddress.ip_address(addr).is_global and not ipaddress.ip_address(addr).is_multicast]
        if not addresses:
            raise ValueError("Private off-origin resource")
        def connect(endpoint, timeout, source):
            last_error = None
            for address in addresses:
                try:
                    return socket.create_connection((address, port), min(timeout, max(.1, deadline-monotonic())), source)
                except OSError as exc:
                    last_error = exc
                    if monotonic() >= deadline:break
            raise last_error
        connection = (http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection)(host, port, timeout=7)
        # Connect to the checked address, keeping the original host for TLS and Host.
        connection._create_connection = connect
        try:
            parts = urlsplit(url)
            connection.request("GET", urlunsplit(("", "", parts.path or "/", parts.query, "")), headers={"User-Agent": "Audilege-Server"})
            with connection.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                    url = urljoin(url, response.getheader("Location"))
                    continue
                if response.status != 200:
                    raise ValueError("Podcast resource unavailable")
                data = bytearray()
                while True:
                    if monotonic() > deadline:
                        raise TimeoutError("Podcast resource timed out")
                    chunk = response.read1(min(65536, LIMIT + 1 - len(data)))
                    if not chunk:break
                    data.extend(chunk)
                    if len(data) > LIMIT:raise ValueError("Podcast resource too large")
                return data.decode("utf-8-sig")
        finally:
            connection.close()
    raise ValueError("Too many redirects")


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.hidden += 1
        elif tag in ("br", "p", "div", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.hidden = max(0, self.hidden - 1)
        elif tag in ("p", "div", "li"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def visible(text):
    parser = PlainText()
    parser.feed(text)
    parser.close()
    return "".join(parser.parts)


def seconds(value):
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, str) and ":" in value:
            fields = value.replace(",", ".").split(":")
            if not 2 <= len(fields) <= 3:
                return None
            result = 0
            for field in fields:
                result = result * 60 + float(field)
        else:
            result = float(value)
        return round(result, 3) if math.isfinite(result) and 0 <= result < 2_147_483 else None
    except (TypeError, ValueError, OverflowError):
        return None


def timed(rows, text_key):
    out = []
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        start = seconds(row.get("startTime", row.get("start")))
        text = row.get(text_key)
        if not isinstance(text, str) or start is None or row.get("toc") is False:
            continue
        label = " ".join(visible(text).split())[:4000]
        if label:
            out.append({"start": start, "text": label})
        if len(out) == MAX_ROWS:
            break
    return sorted(out, key=lambda row: row["start"])


def transcript(body, kind):
    if kind == "application/json":
        payload = json.loads(body)
        return timed(payload.get("segments", []) if isinstance(payload, dict) else [], "body")
    if kind not in ("text/plain", "text/html"):
        entries = []
        for block in re.split(r"\n[ \t]*\n", body.replace("\r\n", "\n").replace("\r", "\n")):
            lines = block.splitlines()
            if not lines or lines[0].startswith(("NOTE", "STYLE", "REGION")):
                continue
            for index in range(min(2, len(lines))):
                cue = re.fullmatch(r"\s*([\d:.,]+)\s+-->\s+[\d:.,]+(?:\s+.*)?", lines[index])
                if cue:
                    entries.append({"start": cue[1], "body": " ".join(lines[index+1:])})
                    break
        return timed(entries, "body")
    text = visible(body) if kind == "text/html" else body
    out = []
    for line in text.splitlines():
        line = line.strip()
        while line:
            split = line.rfind(" ", 0, 1500) if len(line) > 1500 else len(line)
            split = split if split > 0 else min(1500, len(line))
            out.append({"start": None, "text": line[:split]})
            if len(out) == MAX_ROWS:
                return out
            line = line[split:].lstrip()
    return out


def refreshed(feed, refs, previous=None):
    fingerprint = hashlib.sha256(json.dumps(refs, sort_keys=True).encode()).hexdigest()
    now = int(time())
    if previous and previous["fingerprint"] == fingerprint and previous["due"] > now:
        return None
    old = json.loads(previous["data"]) if previous else EMPTY
    data = EMPTY.copy()
    complete = True
    errors = (OSError, ValueError, http.client.HTTPException, RecursionError)
    if refs["chapters"]:
        try:
            source = json.loads(fetch_resource(feed, refs["chapters"]))
            if not isinstance(source, dict) or not isinstance(source.get("chapters"), list):
                raise ValueError("Invalid chapter list")
            data["chapters"] = timed(source["chapters"], "title")
        except errors:
            data["chapters"] = old["chapters"]
            complete = False
    for url, kind, language in refs["transcripts"]:
        try:
            rows = transcript(fetch_resource(feed, url), kind)
        except errors:
            continue
        if rows:
            data.update(transcript=rows, language=language)
            break
    if refs["transcripts"] and not data["transcript"]:
        data.update(transcript=old["transcript"], language=old["language"])
        complete = False
    return {"fingerprint": fingerprint, "due": now + (86400 if complete else 900), "data": json.dumps(data, ensure_ascii=False),
            "available": bool(data["chapters"] or data["transcript"])}


def store(db, book, result):
    if result is not None:
        db.execute("""INSERT INTO podcast_guides(book,fingerprint,due,data,available) VALUES(?,?,?,?,?)
                      ON CONFLICT(book) DO UPDATE SET fingerprint=excluded.fingerprint,due=excluded.due,
                      data=excluded.data,available=excluded.available""",
                   (book, result["fingerprint"], result["due"], result["data"], result["available"]))
