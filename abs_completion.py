"""Resolve per-profile Audiobookshelf completions without changing reading positions."""
from collections import defaultdict
import json
import re
import unicodedata

from media_tools import display_audiobook_title


SCHEMA = """
CREATE TABLE IF NOT EXISTS abs_matches(owner INTEGER,source TEXT,book TEXT,local INTEGER,
    status TEXT NOT NULL,chosen INTEGER,PRIMARY KEY(owner,source,book));
CREATE TABLE IF NOT EXISTS abs_unmarked(owner INTEGER,book INTEGER,PRIMARY KEY(owner,book));
"""


def install(db):
    # One rebuild covers any number of books added between library requests.
    for event in ("INSERT","UPDATE OF title,author,metadata,category,merged_into","DELETE"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS abs_catalog_{event.split()[0]}
            AFTER {event} ON books WHEN EXISTS(SELECT 1 FROM abs_progress WHERE finished=1 AND episode='')
            BEGIN INSERT OR REPLACE INTO server_settings VALUES('abs_match_dirty','1'); END""")
    reconcile(db,force=True)


def key(value):
    value=unicodedata.normalize("NFKC",value or "").casefold()
    return " ".join(re.findall(r"[^\W_]+",value.replace("&"," und ")))


def title_key(value):
    value=display_audiobook_title(value or "")
    return key(re.sub(r"\s*\((ungekürzt|unabridged)\)\s*$","",value,flags=re.I))


def author_keys(value):
    # Audio tags sometimes carry author and narrator credits in the same string.
    credits=re.findall(r"(?:^|[,;])\s*([^();]+?)\s*\((?:Autor(?:in)?|Author)\)",value or "",re.I)
    return {key(name) for name in (credits or [value]) if name}


def rebuild(db):
    imports=list(db.execute("""SELECT p.*,coalesce(nullif(p.label,''),(
        SELECT min(s.title) FROM abs_sessions s WHERE s.owner=p.owner AND s.source=p.source
        AND s.book=p.book AND s.episode='' GROUP BY s.book HAVING count(DISTINCT s.title)=1)) AS title,m.chosen
        FROM abs_progress p LEFT JOIN abs_matches m USING(owner,source,book)
        WHERE p.episode=''"""))
    if not any(r["finished"] for r in imports) and not db.execute("SELECT 1 FROM abs_matches LIMIT 1").fetchone():
        return
    source_authors=defaultdict(list)
    for r in imports:
        source_authors[r["owner"],r["source"],title_key(r["title"])].append(key(r["author"]))
    titles=defaultdict(set)
    catalogue={}
    for b in db.execute("SELECT id,title,author,category,metadata,merged_into FROM books WHERE category<>'podcast'"):
        catalogue[b["id"]]=b
        if b["merged_into"] is not None:continue
        meta=json.loads(b["metadata"])
        for name in (b["title"],meta.get("title")):
            label=title_key(name)
            if not label:continue
            titles[label].add(b["id"])
            if meta.get("series") and meta.get("volume") is not None:
                titles[label+" "+key(str(meta["series"])+" "+str(meta["volume"]))].add(b["id"])
    db.execute("DELETE FROM abs_matches")
    for r in imports:
        if not r["finished"]:continue
        title=title_key(r["title"])
        candidates=titles.get(title,set())
        if r["author"]:
            source_names=author_keys(r["author"])
            authors={bid for bid in candidates if author_keys(catalogue[bid]["author"]) & source_names}
            candidates=authors or {bid for bid in candidates if not catalogue[bid]["author"]}
        preferred="audio" if r["audio"] and not r["ebook"] else "ebook" if r["ebook"] and not r["audio"] else None
        if preferred:
            candidates={bid for bid in candidates if catalogue[bid]["category"] in (preferred,"audilege")} or candidates
        names=source_authors[r["owner"],r["source"],title]
        unclear=len(names)>1 and ("" in names or names.count(key(r["author"]))>1)
        chosen=r["chosen"]
        seen=set()
        while chosen in catalogue and catalogue[chosen]["merged_into"] is not None and chosen not in seen:
            seen.add(chosen)
            chosen=catalogue[chosen]["merged_into"]
        chosen=chosen if chosen in catalogue and chosen not in seen else None
        local=chosen or (next(iter(candidates)) if len(candidates)==1 and not unclear else None)
        status="matched" if local else "ambiguous" if candidates else "missing"
        db.execute("INSERT INTO abs_matches VALUES(?,?,?,?,?,?)",
                   (r["owner"],r["source"],r["book"],local,status,chosen))
    db.execute("""DELETE FROM player_items AS p WHERE kind='played' AND value='abs' AND
        (NOT EXISTS (SELECT 1 FROM abs_matches m WHERE m.owner=p.owner AND m.local=p.book)
         OR EXISTS (SELECT 1 FROM abs_unmarked u WHERE u.owner=p.owner AND u.book=p.book))""")
    removed=db.execute("SELECT changes()").fetchone()[0]
    db.execute("""INSERT OR IGNORE INTO player_items SELECT DISTINCT m.owner,m.local,'played','abs'
        FROM abs_matches m WHERE m.local IS NOT NULL AND NOT EXISTS
        (SELECT 1 FROM abs_unmarked u WHERE u.owner=m.owner AND u.book=m.local)""")
    if removed or db.execute("SELECT changes()").fetchone()[0]:
        db.execute("INSERT OR REPLACE INTO server_settings VALUES('catalog_revision',lower(hex(randomblob(16))))")


def reconcile(db,force=False):
    def dirty():
        return db.execute("SELECT 1 FROM server_settings WHERE key='abs_match_dirty'").fetchone()
    if not force and not dirty():return
    own=not db.in_transaction
    if own:db.execute("BEGIN IMMEDIATE")
    try:
        if force or dirty():
            rebuild(db)
            db.execute("DELETE FROM server_settings WHERE key='abs_match_dirty'")
        if own:db.commit()
    except Exception:
        if own:db.rollback()
        raise


def choose(db,owner,data):
    target=data.get("target")
    source,book=data.get("source"),data.get("book")
    if type(target) is not int or not isinstance(source,str) or not isinstance(book,str):
        raise ValueError("Ungültige Buchzuordnung.")
    db.execute("BEGIN IMMEDIATE")
    if not db.execute("""SELECT 1 FROM abs_progress WHERE owner=? AND source=? AND book=?
        AND episode='' AND finished=1""",(owner,source,book)).fetchone():
        raise KeyError("Unbekannter Abschluss.")
    if not db.execute("SELECT 1 FROM books WHERE id=? AND merged_into IS NULL AND category<>'podcast'",(target,)).fetchone():
        raise KeyError("Unbekanntes Buch.")
    db.execute("INSERT OR REPLACE INTO abs_matches VALUES(?,?,?,?,'matched',?)",(owner,source,book,target,target))
    db.execute("DELETE FROM abs_unmarked WHERE owner=? AND book=?",(owner,target))
    reconcile(db,force=True)
    return {"matchedBookId":target,"matchStatus":"matched"}
