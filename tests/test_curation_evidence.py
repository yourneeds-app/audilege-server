import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import curation
from library import Library
from server import companion_choices


class CurationEvidenceTest(unittest.TestCase):
    """All books, people and series used by this test library are fictional."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Library(Path(temp.name))
        self.lib.user("fixture", "fictional-password")
        with self.lib.db() as db:
            self.config = curation.config(db)

    def add(self, category, title, author="Fixture Author", **info):
        with self.lib.db() as db:
            return db.execute("INSERT INTO books(title,author,category,metadata) VALUES(?,?,?,?)",
                              (title, author, category, json.dumps(info))).lastrowid

    def review(self, ids, checks):
        with self.lib.db() as db:
            job = db.execute("INSERT INTO review_jobs VALUES(NULL,'running','')").lastrowid
        curation.run_job(self.lib, job, self.config, 1, ids, checks, auto_apply=True)
        with self.lib.db() as db:
            result = db.execute("SELECT state,note FROM review_jobs WHERE id=?", (job,)).fetchone()
            self.assertEqual(result["state"], "done", result["note"])
            return [dict(r) for r in db.execute("SELECT * FROM suggestions ORDER BY id")]

    def test_local_companion_supplies_series_and_volume_without_model(self):
        audio = self.add("audio", "Vol 03 - Fixture", author="Fixture Author (Autor), Fictional Voice (Sprecher)")
        ebook = self.add("ebook", "Fixture (Example Series, Buch 3)", series="Example Series", volume="3")
        self.add("ebook", "Different title", series="Example Series", volume="2")
        rows = self.review([audio, ebook], ["series", "pair"])
        self.assertEqual({(r["field"], r["new"], r["state"]) for r in rows}, {
            ("series","Example Series","applied"), ("volume","3","applied"), ("companion",str(ebook),"applied")})
        with self.lib.db() as db:
            pid = next(r["id"] for r in rows if r["field"] == "companion")
            curation.decide(db, {"id":pid,"action":"undo"})
        self.review([ebook, audio], ["pair"])
        with self.lib.db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM library_links").fetchone())

    def test_multiple_candidates_are_reviewable_without_auto_link(self):
        audio = self.add("audio", "Fixture")
        ebooks = [self.add("ebook", "Fixture", isbn=isbn) for isbn in ("9780306406157","9780140449136")]
        self.add("ebook", "Fixture", author="Unrelated Author")
        rows = self.review([audio, *ebooks], ["pair"])
        self.assertEqual([(r["new"],r["state"]) for r in rows], [(str(i),"pending") for i in ebooks])
        with self.lib.db() as db:
            curation.decide(db, {"id":rows[1]["id"],"action":"approve"})
            with self.assertRaises(ValueError):
                curation.decide(db, {"id":rows[0]["id"],"action":"approve"})

    def test_alignment_dialog_prefers_unique_confirmed_pair_in_either_direction(self):
        ebook = self.add("ebook","Fixture")
        neighbour = self.add("audio","Different work in the same folder")
        partner = self.add("audio","Fixture")
        with self.lib.db() as db:
            folder = self.lib.data/"Fictional collection"/"Book"
            db.executemany("INSERT INTO scanned_media(source,signature,book) VALUES(?,'fixture',?)",
                           [(str(folder/"book.epub"),ebook),(str(folder),neighbour)])
            self.assertEqual(companion_choices(db,ebook)["suggested"],neighbour)
        self.review([ebook],["pair"])
        with self.lib.db() as db:
            self.assertEqual(companion_choices(db,ebook)["suggested"],partner)
            self.assertEqual(companion_choices(db,partner)["suggested"],ebook)
            self.assertIsNone(companion_choices(db,neighbour)["suggested"])
            db.execute("INSERT INTO library_links VALUES(?,'companion',?)",(neighbour,str(ebook)))
            self.assertIsNone(companion_choices(db,ebook)["suggested"])
            self.assertIsNone(companion_choices(db,partner)["suggested"])

    def test_conflicting_folder_peer_and_catalogue_never_auto_assign(self):
        fields = {"title":"Fixture", "author":"Fixture Author", "category":"ebook"}
        hit = dict(fields,series="Catalogue Series",volume="4",source="google")
        folder = {"series":"Folder Series","volume":"5"}
        peer = dict(fields,series="Catalogue Series",volume="4.5",category="audio",id=2)
        self.assertFalse(curation.verified_addition(fields,"series","Folder Series",folder,[hit],folder))
        self.assertFalse(curation.verified_addition(fields,"series","Catalogue Series",hit,[hit],folder))
        self.assertFalse(curation.verified_addition(dict(fields,series=hit["series"]),"volume","4",hit,[hit],{},[peer]))
        self.assertTrue(curation.verified_addition(dict(fields,series=hit["series"]),"volume","4",hit,[hit],{},[peer|{"volume":"04,0"}]))

    def test_model_sees_edition_and_series_data_for_related_books_only(self):
        audio = self.add("audio", "Vol 04 - Fictional novel")
        ebook = self.add("ebook", "Fictional novel", series="Fixture series",volume="4", isbn="9780306406157")
        other = self.add("ebook", "Unrelated novel",author="Other author")
        with self.lib.db() as db:
            self.config = curation.save_config(self.lib,db,self.config|{"enabled":True,"model":"fixture"})
        with patch.object(curation,"infer",return_value=[]) as model:
            self.review([audio],["pair","series"])
        data = json.loads(model.call_args.args[2].split("Data: ",1)[1])
        self.assertEqual(data[f"peer:{ebook}"]["volume"],"4")
        self.assertEqual(data[f"peer:{ebook}"]["isbn"],"9780306406157")
        self.assertNotIn(f"peer:{other}",data)

    def test_work_and_edition_identifiers_are_distinct(self):
        local = {"category":"ebook","isbn":"0-306-40615-2"}
        self.assertTrue(curation.same_edition(local,{"isbn":"9780306406157","source":"google"}))
        self.assertFalse(curation.same_edition(local,{"isbn":"9780306406157","source":"audible-de"}))
        self.assertFalse(curation.same_edition(local,{"isbn":"9780306406157","recordType":"work"}))
        self.assertFalse(curation.same_edition(local|{"category":"audilege"},{"isbn":"9780306406157"}))
        fields = {"title":"Fixture","author":"Fixture Author","series":"Example Series","volume":"3,5"}
        self.assertTrue(curation.same_work(fields,fields|{"volume":"03.50"}))
        self.assertFalse(curation.same_work(fields,fields|{"volume":"3"}))
        self.assertFalse(curation.same_work({"title":"Vol 03 - Fixture","author":"Fixture Author"},fields))
        self.assertTrue(curation.same_work(fields,fields|{"author":"Author, Fixture"}))
