import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

import curation
import metadata
from books import epub_fields
from library import Library
from test_server import epub


class EditionCoverReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.lib = Library(root / "library")
        self.lib.user("fixture", "fictional-test-account")
        path = root / "fixture.epub"
        path.write_bytes(epub(audio=True))
        self.book = self.lib.import_tracks([(path, path.name)], {"category": "ebook"})
        self.image = (Path(__file__).resolve().parents[1] / "web/icon.webp").read_bytes()
        self.print_hit = dict(title="Fiktives Testbuch", author="Test", isbn="9780306406157",
                              source="google", image="https://books.google.com/fictional")
        self.audio_hit = self.print_hit | {"source":"audible-de", "asin":"B0000TEST1",
                                           "image":"https://m.media-amazon.com/images/I/fictional"}
        with self.lib.db() as db:
            self.cfg = curation.save_config(self.lib, db, curation.config(db) | {"sources":["google","audible-de"]})

    def review(self, hits, *, model=()):
        with self.lib.db() as db:
            job = db.execute("INSERT INTO review_jobs(state,note) VALUES('running','')").lastrowid
            config = curation.save_config(self.lib, db, self.cfg | {"enabled":bool(model), "model":"fixture" if model else ""})
        with patch.object(metadata,"search",return_value={"matches":hits,"unavailable":[]}), \
                patch.object(curation,"infer",return_value=list(model)), patch.object(metadata,"fetch_cover",return_value=self.image) as fetch:
            curation.run_job(self.lib,job,config,1,[self.book],["cover"],auto_apply=True)
        with self.lib.db() as db:
            state,note = db.execute("SELECT state,note FROM review_jobs WHERE id=?", (job,)).fetchone()
            self.assertEqual(state, "done", note)
            rows = db.execute("SELECT field,new,state FROM suggestions WHERE book=? ORDER BY id", (self.book,))
            return [tuple(row) for row in rows], fetch.call_count

    def test_existing_book_art_still_finds_audio_and_rejects_wrong_role_from_model(self):
        with self.lib.db() as db:
            db.execute("INSERT INTO role_covers VALUES(?,?,?,?)",(self.book,"book","image/webp",self.image))
        wrong = dict(kind="cover",field="audio",value=self.print_hit["image"],evidence="0",reason="Fiktiver Modellfehler")
        rows, calls = self.review([self.print_hit, self.audio_hit], model=[wrong])
        self.assertEqual(rows,[("audio",self.audio_hit["image"],"pending")])
        self.assertEqual(calls,0)

    def test_known_audio_edition_applies_and_undo_survives_repeat_review(self):
        with self.lib.db() as db:
            db.execute("UPDATE books SET category='audio',metadata=? WHERE id=?", (json.dumps({"asin":"B0000TEST1"}),self.book))
        rows, calls = self.review([self.print_hit,self.audio_hit])
        self.assertEqual((rows,calls),([("audio",self.audio_hit["image"],"applied")],1))
        with self.lib.db() as db:
            proposal = db.execute("SELECT id FROM suggestions").fetchone()[0]
            curation.decide(db,{"id":proposal,"action":"undo"})
        rows, calls = self.review([self.print_hit,self.audio_hit])
        self.assertEqual((rows,calls),([("audio",self.audio_hit["image"],"undone")],0))

    def test_ambiguous_audio_covers_stay_pending_and_print_is_separate(self):
        with self.lib.db() as db:
            db.execute("UPDATE books SET category='audio',metadata=? WHERE id=?", (json.dumps({"asin":"B0000TEST1"}),self.book))
        alternate = self.audio_hit | {"image":"https://m.media-amazon.com/images/I/alternate"}
        rows, calls = self.review([self.audio_hit, self.print_hit, alternate])
        self.assertEqual(set(rows),{("audio",hit["image"],"pending") for hit in (self.audio_hit,alternate)})
        self.assertEqual(calls,0)

    def test_completed_readalong_keeps_edition_ids_separate(self):
        with self.lib.db() as db:
            peer = db.execute("INSERT INTO books(title,author,category,metadata,merged_into) VALUES(?,?,'audio',?,?)",
                              ("Fiktives Testbuch","Test",json.dumps({"asin":"B0000TEST1"}),self.book)).lastrowid
            db.execute("UPDATE books SET metadata=? WHERE id=?", (json.dumps({"isbn":"9780306406157"}),self.book))
            db.execute("""INSERT INTO jobs(book,owner,folder,language,state,note,companion)
                       VALUES(?,1,'fixture','de','done','',?)""",(self.book,peer))
        rows,calls = self.review([self.audio_hit,self.print_hit])
        self.assertEqual(set(rows),{("audio",self.audio_hit["image"],"applied"),("book",self.print_hit["image"],"applied")})
        self.assertEqual(calls,2)

    def test_scan_cover_appearing_after_review_takes_precedence(self):
        rows,_ = self.review([self.audio_hit])
        self.assertEqual(rows[0][2], "pending")
        with self.lib.db() as db:
            proposal = db.execute("SELECT id FROM suggestions").fetchone()[0]
            db.execute("INSERT INTO scanned_covers(book,signature,mime,image,role) VALUES(?,'fixture','image/webp',?,'audio')",
                       (self.book,self.image))
            with self.assertRaisesRegex(ValueError,"inzwischen"):
                curation.decide(db,{"id":proposal,"action":"approve"},lib=self.lib)
        rows,_ = self.review([self.audio_hit])
        self.assertEqual(rows[0][2], "superseded")

    def test_epub_series_position_belongs_to_the_same_collection(self):
        values = epub_fields(ElementTree.fromstring("""<metadata>
            <meta property="belongs-to-collection" id="set">Fiktive Gesamtausgabe</meta>
            <meta property="collection-type" refines="#set">set</meta>
            <meta property="group-position" refines="#set">10</meta>
            <meta property="belongs-to-collection" id="series">Fiktive Reihe</meta>
            <meta property="collection-type" refines="#series">series</meta>
            <meta property="group-position" refines="#series">2.5</meta></metadata>"""))
        self.assertEqual((values["series"],values["volume"]),("Fiktive Reihe","2.5"))
