"""Fictional local library. No provider, network access or real book files needed."""
import json
import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cover_review
import curation
import metadata
from library import Library
from test_server import epub


def picture(w, h, blank=False):
    def chunk(tag, data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I", zlib.crc32(tag+data))
    line=bytes(w) if blank else bytes(i*255//w for i in range(w))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,0,0,0,0))
            +chunk(b"IDAT",zlib.compress((b"\0"+line)*h))+chunk(b"IEND",b""))


class SmartSearchTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib=Library(Path(tmp.name)/"library")
        self.lib.user("fixture","fictional-password")
        self.work=dict(title="Fiktives Buch",author="Fiktive Autorin")
        self.hit=self.work|dict(source="audible-de",asin="B0000TEST1")
        self.sources=["audible-de","google"]
        self.search=self.enter_patch(patch.object(metadata,"search",return_value={"matches":[]}))
        self.model=self.enter_patch(patch.object(curation,"infer",return_value=[]))
        self.fetch=self.enter_patch(patch.object(metadata,"fetch_cover",return_value=picture(192,192)))

    def enter_patch(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def add(self,category="audio",**info):
        with self.lib.db() as db:
            return db.execute("INSERT INTO books(title,author,category,metadata) VALUES(?,?,?,?)",
                              (self.work["title"],self.work["author"],category,json.dumps(info))).lastrowid

    def enable(self):
        with self.lib.db() as db:
            curation.save_config(self.lib,db,curation.config(db)|dict(enabled=True,model="fixture",sources=self.sources))

    def preview(self,book,term="Fixture"):
        response=curation.smart_search(self.lib,book,term,self.sources)
        return response,{item["field"]:item for item in response["suggestions"]}

    def background(self,*ids,changed=False):
        with self.lib.db() as db:
            cfg=curation.config(db)
            job=db.execute("INSERT INTO review_jobs VALUES(NULL,'running','')").lastrowid
        curation.run_job(self.lib,job,cfg,1,ids,["series","metadata","cover"],changed,auto_apply=True)
        with self.lib.db() as db:
            state=curation.job_state(db.execute("SELECT * FROM review_jobs WHERE id=?",(job,)).fetchone())
            self.assertEqual(state["state"],"done",state)
            return state

    def test_selected_queries_and_field_evidence_only(self):
        self.enable()
        book=self.add(narrator="Fiktive Stimme",asin=self.hit["asin"],
                      description="Nur https://example.invalid/?password=no und C:\\private\\file.epub",
                      privateNote="secret",_protected=["publisher"])
        print_hit=self.work|dict(source="google",isbn="9780306406157",year="2000",series="Fiktiv",volume="3.5")
        audio_hit=self.hit|dict(year="2001",publisher="Verlag",tags="Roman")
        self.search.side_effect=[{"matches":[print_hit]},{"matches":[audio_hit,print_hit]}]
        self.model.side_effect=[
            [dict(kind="search",evidence="https://invalid.invalid"),dict(kind="search",evidence="narrator")],
            [dict(kind="metadata",field="tags",value="Roman",evidence="0"),
             dict(kind="metadata",field="description",value="Hallucination",evidence="0"),
             dict(kind="search",evidence="title")]]
        response,s=self.preview(book)
        self.assertEqual(response["queries"],["Fixture","Fiktives Buch Fiktive Stimme"])
        self.assertEqual(response["aiStatus"],"used")
        self.assertEqual([x.args[1] for x in self.search.call_args_list],[self.sources]*2)
        self.assertEqual(len(response["matches"]),2)
        self.assertEqual(set(s),{"series","volume","tags","year"})
        self.assertEqual((s["year"]["value"],s["year"]["source"]),("2001","Audible.de"))
        self.assertIn("Modell",s["tags"]["reason"])
        self.assertTrue(all(x["automatic"] for x in s.values()))
        for request in self.model.call_args_list:
            self.assertNotRegex(request.args[2],r"secret|private|password|https://")
        with self.lib.db() as db:
            self.assertNotIn("series",curation.book_fields(db,book))
            self.assertIsNone(db.execute("SELECT 1 FROM suggestions").fetchone())

    def test_model_selects_alternative_but_cannot_supply_query_text(self):
        self.enable()
        book=self.add(originalTitle="Fictional title")
        self.model.return_value=[dict(kind="search",evidence="original-0",value="Invented title")]
        response,_=self.preview(book)
        self.assertEqual(response["queries"],["Fixture","Fictional title Fiktive Autorin"])
        self.assertEqual(self.model.call_count,2)

    def test_unavailable_model_keeps_catalogue_preview_private_and_retryable(self):
        self.enable()
        book=self.add()
        self.model.side_effect=ValueError("provider error at https://private.invalid/key")
        self.search.return_value={"matches":[self.hit|dict(series="Fiktiv")]}
        response,s=self.preview(book)
        self.assertEqual(response["aiStatus"],"fallback")
        self.assertFalse(s["series"]["automatic"])
        state=self.background(book,changed=True)
        self.assertIn("Modell",state["note"])
        self.assertNotIn("private",json.dumps([state,response]))
        with self.lib.db() as db:
            self.assertNotIn("series",curation.book_fields(db,book))
            self.assertIsNone(db.execute("SELECT 1 FROM review_signatures").fetchone())

    def test_manual_credits_only_in_current_unambiguous_context(self):
        book=self.add()
        previous=self.add()
        with self.lib.db() as db:
            curation.record_corrections(db,previous,self.work,{"author":"Korrektur"})
            db.execute("UPDATE books SET author='Korrektur' WHERE id=?",(previous,))
        response,s=self.preview(book)
        self.assertEqual(response["aiStatus"],"off")
        self.model.assert_not_called()
        self.assertFalse(s["author"]["automatic"])
        self.assertEqual(s["author"]["value"],"Korrektur")
        with self.lib.db() as db:
            db.execute("UPDATE books SET author=? WHERE id=?",(self.work["author"],previous))
            curation.forget_corrections(db,previous)
            self.assertIsNone(db.execute("SELECT 1 FROM metadata_corrections").fetchone())
        self.assertNotIn("author",self.preview(book)[1])

    def test_partial_import_review_waits_for_next_retry(self):
        with self.lib.db() as db:
            cfg=curation.config(db)|dict(autoImports=True,sources=["google"])
            curation.save_config(self.lib,db,cfg,1)
        path=self.lib.data/"fixture.epub"
        path.write_bytes(epub())
        self.lib.import_tracks([(path,path.name)],{"category":"ebook"})
        self.search.return_value={"matches":[],"unavailable":["Google Books"]}
        with patch.object(curation.threading,"Thread") as thread:
            curation.start_import_review(self.lib)
            thread.call_args.kwargs["target"]()
        with self.lib.db() as db:
            self.assertGreater(db.execute("SELECT retry_after FROM auto_review_queue").fetchone()[0],0)
            self.assertIsNone(db.execute("SELECT 1 FROM review_signatures").fetchone())
        with patch.object(curation.threading,"Thread") as thread:
            curation.start_import_review(self.lib)
            thread.assert_not_called()

    def test_inventory_lists_each_duplicate_pair_once(self):
        a,b=self.add(),self.add()
        self.enable()
        with self.lib.db() as db:
            job=db.execute("INSERT INTO review_jobs VALUES(NULL,'running','')").lastrowid
            cfg=curation.config(db)
        self.assertTrue(curation.run_job(self.lib,job,cfg,1,[a,b],["inventory"],auto_apply=True))
        with self.lib.db() as db:
            rows=[tuple(r) for r in db.execute("SELECT book,new,state FROM suggestions WHERE field='duplicate'")]
            self.assertEqual(rows,[(a,str(b),"pending")])
            self.assertIsNone(db.execute("SELECT 1 FROM library_links").fetchone())

    def test_choice_never_combines_conflicting_series_positions(self):
        book=self.add()
        self.enable()
        self.search.return_value={"matches":[self.hit|dict(series="Fiktiv A",volume="4"),
                                            self.hit|dict(series="Fiktiv B",volume="9")]}
        self.model.return_value=[dict(kind="series",field="series",value="Fiktiv B",evidence="1"),
                                 dict(kind="series",field="volume",value="4",evidence="0")]
        _,s=self.preview(book)
        self.assertEqual((s["series"]["value"],s["volume"]["value"]),("Fiktiv B","9"))
        self.assertFalse(s["series"]["automatic"] or s["volume"]["automatic"])

    def test_credit_cleanup_preserves_author_and_separates_narrator(self):
        self.work["author"]="Fiktive Autorin (Autorin), Fiktive Stimme (Sprecher)"
        book=self.add()
        _,s=self.preview(book)
        self.assertEqual((s["author"]["value"],s["narrator"]["value"]),("Fiktive Autorin","Fiktive Stimme"))
        self.assertFalse(s["author"]["automatic"] or s["narrator"]["automatic"])

    def test_pending_decision_and_late_import_respect_locks(self):
        self.enable()
        book=self.add(_protected=["series"])
        self.search.return_value={"matches":[self.hit|dict(series="Fiktiv",year="2014")]}
        self.background(book)
        with self.lib.db() as db:
            self.assertNotIn("series",curation.book_fields(db,book))
            pid=db.execute("SELECT id FROM suggestions WHERE field='year'").fetchone()[0]
            db.execute("UPDATE books SET metadata=? WHERE id=?",(json.dumps({"_protected":["year"]}),book))
            with self.assertRaisesRegex(ValueError,"geschützt"):
                curation.decide(db,dict(action="approve",id=pid),lib=self.lib)
        def late(*args):
            with self.lib.db() as db:
                db.execute("UPDATE books SET title='Geändert' WHERE id=?",(book,))
            return {"matches":[self.hit|dict(series="Fiktiv")]}
        self.search.side_effect=late
        state=self.background(book)
        self.assertIn("übersprungen",state["note"])
        with self.lib.db() as db:
            self.assertNotIn("series",curation.book_fields(db,book))

    def test_podcast_exclusion_and_progress_on_skipped_titles(self):
        self.enable()
        book,podcast=self.add(),self.add("podcast")
        handler=SimpleNamespace(lib=self.lib,body=lambda:{"checks":["series"],"book":podcast})
        with self.lib.db() as db:
            with self.assertRaisesRegex(ValueError,"Podcast"):
                curation.route(handler,db,1,"run","POST")
            handler.body=lambda:{"checks":["series"]}
            with patch.object(curation.threading,"Thread") as thread:
                curation.route(handler,db,1,"run","POST")
                self.assertEqual(thread.call_args.kwargs["args"][4],[book])
        with self.assertRaisesRegex(ValueError,"Podcast"):
            self.preview(podcast)
        self.background(book,changed=True)
        self.model.reset_mock()
        state=self.background(book,podcast,changed=True)
        self.model.assert_not_called()
        self.assertEqual((state["processed"],state["total"]),(2,2))

    def test_distinct_edition_images_and_manual_preview_no_cover_writes(self):
        path=self.lib.data/"fixture.epub"
        path.write_bytes(epub(audio=True))
        book=self.lib.import_tracks([(path,path.name)],{"category":"ebook"})
        with self.lib.db() as db:
            db.execute("UPDATE books SET title=?,author=? WHERE id=?",(*self.work.values(),book))
        book_hit=self.work|dict(source="google",image="https://books.google.com/fictional")
        audio_hit=self.hit|dict(image="https://m.media-amazon.com/images/I/fictional")
        self.search.return_value={"matches":[book_hit,audio_hit]}
        self.fetch.side_effect=lambda url:picture(160,240) if url==book_hit["image"] else picture(160,160)
        response,s=self.preview(book)
        self.assertEqual(s["bookCover"]["value"],book_hit["image"])
        self.assertEqual(s["audioCover"]["value"],audio_hit["image"])
        self.assertTrue(all(h["coverUsable"] for h in response["matches"]))
        with self.lib.db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM role_covers").fetchone())
            db.execute("UPDATE books SET metadata=? WHERE id=?",(json.dumps({"_protected":["bookCover"]}),book))
        self.fetch.side_effect=lambda url:picture(160,240)
        response,s=self.preview(book)
        self.assertFalse(s)
        self.assertTrue(any(hit.get("coverUsable") is False for hit in response["matches"]))

    def test_decoder_content_and_shape(self):
        self.assertTrue(cover_review.assess(picture(192,192),"audio")[0])
        self.assertFalse(cover_review.assess(picture(320,180),"audio")[0])
        self.assertFalse(cover_review.assess(picture(40,40),"book")[0])
        if shutil.which("ffmpeg"):
            self.assertFalse(cover_review.assess(picture(192,192,blank=True),"audio")[0])

    def test_incompatible_identifiers_languages_and_formats_do_not_match(self):
        fields=self.hit|dict(category="audio",language="de",isbn="9780306406157")
        for mismatch in ({"language":"en"},{"abridgment":"abridged"},{"asin":"B0000TEST2"},
                         {"isbn":"9780140449136"},{"source":"google"}):
            self.assertFalse(curation.same_edition(fields,self.hit|mismatch))
        self.assertFalse(curation.same_work(fields,self.hit|dict(language="eng")))
        self.assertTrue(curation.same_work(fields,self.hit|dict(language="german")))
