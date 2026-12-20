"""Keep book and audiobook artwork tied to their respective editions."""
import io
import json
import shutil
import subprocess

from books import audio_art_path, resource, source_audio_art
from media_tools import front_image_size
import metadata


def sources(db, book, fields):
    category = fields["category"]
    if category in ("ebook", "audio"):
        return {"audio" if category == "audio" else "book": fields}
    if category != "audilege":
        return {}
    # A standalone readalong has one metadata record, without separate edition IDs.
    result = {role: {"title": fields["title"], "author": fields["author"]}
              for role in ("book", "audio")}
    companion = db.execute("""SELECT b.category,b.metadata,b.title,b.author FROM jobs j
        JOIN books b ON b.id=j.companion AND b.merged_into=j.book
        WHERE j.book=? AND j.state='done' ORDER BY j.id DESC LIMIT 1""", (book,)).fetchone()
    if companion and companion["category"] in ("ebook", "audio"):
        role = "book" if companion["category"] == "ebook" else "audio"
        result[role] = json.loads(companion["metadata"]) | {
            "category": companion["category"], "title": companion["title"], "author": companion["author"]}
        other = "audio" if role == "book" else "book"
        result[other] = fields | {"category": "audio" if other == "audio" else "ebook"}
    return result


def missing(lib, db, book, fields, editions):
    if not editions:
        return set()
    if not db.execute("SELECT edition FROM books WHERE id=? AND edition IS NOT NULL", (book,)).fetchone():
        return set()
    current, folder = lib.edition(db, book)
    present = {row[0] for row in db.execute("SELECT role FROM role_covers WHERE book=?", (book,))}
    present.update(row[0] for row in db.execute("""SELECT role FROM scanned_covers WHERE mime IS NOT NULL
        AND (book=? OR book IN (SELECT id FROM books WHERE merged_into=?))""", (book, book)))
    primary = "audio" if fields["category"] == "audio" else "book"
    if db.execute("SELECT 1 FROM book_covers WHERE book=?", (book,)).fetchone():
        present.add(primary)
    if current["cover"] and resource(folder, current["cover"]).is_file():
        present.add(primary)
    if "audio" in editions and "audio" not in present:
        if audio_art_path(folder):
            present.add("audio")
        else:
            previous = db.execute("""SELECT e.folder FROM editions e JOIN books b ON e.book=b.id
                WHERE (b.id=? OR b.merged_into=?) AND e.cover IN ('cover.jpg','cover.png','cover.webp')
                ORDER BY e.id DESC""", (book, book))
            if any(source_audio_art(lib.data/"editions"/row[0]) for row in previous):
                present.add("audio")
    locks = fields.get("_protected", [])
    return {role for role in editions.keys() - present if role+"Cover" not in locks}


def image_size(image):
    """Bound the decoder input in pixels as well as compressed bytes."""
    if metadata.image_type(image) != "image/webp":
        return front_image_size(io.BytesIO(image))
    if len(image) < 30:
        return 0, 0
    kind = image[12:16]
    if kind == b"VP8L" and image[20] == 47:
        bits = int.from_bytes(image[21:25], "little")
        return (bits & 16383)+1, ((bits >> 14) & 16383)+1
    if kind == b"VP8X":
        return int.from_bytes(image[24:27], "little")+1, int.from_bytes(image[27:30], "little")+1
    if kind == b"VP8 " and image[23:26] == b"\x9d\x01\x2a":
        return int.from_bytes(image[26:28], "little") & 16383, int.from_bytes(image[28:30], "little") & 16383
    return 0, 0


def assess(image, role):
    """No uploads. Catch thumbnails, mismatched formats and nearly blank placeholders."""
    width, height = image_size(image)
    size = f"{width} × {height} px"
    if min(width, height) < 96 or width * height > 25_000_000 or max(width,height) > 8192:
        return False, size + " · Auflösung prüfen"
    if role == "audio" and not .86 <= width / height <= 1.16:
        return False, size + " · Kein quadratisches Hörbuchcover"
    if role == "book" and not .42 <= width / height <= 1.03:
        return False, size + " · Ungewöhnliches Buchformat"
    if tool := shutil.which("ffmpeg"):
        codec = {"image/png":"png","image/jpeg":"mjpeg","image/webp":"webp"}[metadata.image_type(image)]
        try:
            data = subprocess.run(
                [tool,"-nostdin","-v","error","-protocol_whitelist","pipe","-max_pixels","25000000",
                 "-threads","1","-f","image2pipe","-c:v",codec,"-i","pipe:0","-frames:v","1",
                 "-filter_threads","1","-vf","scale=32:32","-pix_fmt","gray","-f","rawvideo","pipe:1"],
                input=image, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=4, check=True,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout
        except (OSError, subprocess.SubprocessError):
            return False, size + " · Bildprüfung fehlgeschlagen"
        if len(data) != 1024:
            return False, size + " · Ungültige Bilddaten"
        pixels = sorted(data)
        if pixels[-12] - pixels[12] < 7:
            return False, size + " · Nahezu einfarbiges Bild"
        return True, size + " · Format und Kontrast geprüft"
    return True, size + " · Format geprüft"


def candidates(fields, editions, missing_roles, hits, same_work, same_edition, field_key):
    """Return rank-ordered alternatives per role and unambiguous automatic choices."""
    ranked = {}
    for index, hit in enumerate(hits):
        role = metadata.cover_role(hit)
        if role not in missing_roles or not hit.get("image") or hit.get("coverUsable") is False:
            continue
        try:
            url = metadata.cover_url(hit["image"])
        except ValueError:
            continue
        local = editions[role]
        exact = bool(local.get("category") and same_edition(local, hit))
        if not exact and not (same_work(local, hit) or same_work(fields, hit)):
            continue
        def agrees(key):
            return bool(local.get(key) and hit.get(key) and field_key(key, local[key]) == field_key(key, hit[key]))
        if any(local.get(k) and hit.get(k) and not agrees(k) for k in ("series", "volume", "asin", "narrator")):
            continue
        edition_details = ("narrator", "publisher", "year")
        corroborated = (role == "audio" and agrees("narrator") and (agrees("publisher") or agrees("year"))
                        and not any(local.get(k) and hit.get(k) and not agrees(k)
                                    for k in (*edition_details, "isbn", "asin")))
        if exact and local.get("author") and hit.get("author") and not same_work(local | {"isbn": "", "asin": ""}, hit):
            continue
        score = 3 if exact else 2 if corroborated else 1
        previous = ranked.setdefault(role, {}).get(url)
        if previous is None or previous[0] < score:
            ranked[role][url] = (score, index)
    proposals, automatic = [], {}
    for role, options in ranked.items():
        best = max(score for score, _ in options.values())
        winners = [url for url, (score, _) in options.items() if score == best]
        if len(winners) == 1 and best > 1 and not any(
                winners[0] in others for other_role, others in ranked.items() if other_role != role):
            automatic[role] = winners[0]
        for url in winners:
            score, index = options[url]
            reason = {3: "Ausgabenkennung stimmt überein.", 2: "Sprecher und Ausgabedaten stimmen überein.",
                      1: "Titel und Autor passen. Die genaue Ausgabe bitte prüfen."}[score]
            proposals.append(dict(kind="cover", field=role, value=url, evidence=str(index), reason=reason))
    return proposals, automatic
