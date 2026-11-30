"""Keep book and audiobook artwork tied to their respective editions."""
import json

from books import audio_art_path, resource, source_audio_art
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
    return editions.keys() - present


def candidates(fields, editions, missing_roles, hits, same_work, same_edition, field_key):
    """Return rank-ordered alternatives per role and unambiguous automatic choices."""
    ranked = {}
    for index, hit in enumerate(hits):
        role = metadata.cover_role(hit)
        if role not in missing_roles or not hit.get("image"):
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
        if any(local.get(k) and hit.get(k) and not agrees(k) for k in ("series", "volume")):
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
        if len(winners) == 1 and best > 1:
            automatic[role] = winners[0]
        for url in winners:
            score, index = options[url]
            reason = {3: "Ausgabenkennung stimmt überein.", 2: "Sprecher und Ausgabedaten stimmen überein.",
                      1: "Titel und Autor passen. Die genaue Ausgabe bitte prüfen."}[score]
            proposals.append(dict(kind="cover", field=role, value=url, evidence=str(index), reason=reason))
    return proposals, automatic
