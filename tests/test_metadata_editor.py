"""HTTP integration tests against an isolated, fictional library and a local test server."""
import base64
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import curation
import metadata
import podcasts
import test_server
from test_smart_search import picture


ROOT = "/web/admin/metadata"


def art(w,h):
    return {"data":base64.b64encode(picture(w,h)).decode("ascii")}


class MetadataEditorTest(unittest.TestCase):
    def setUp(self):
        fixture=test_server.ServerTest()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.lib=fixture.lib
        self.call=fixture.call
        self.book=self.call("/web/books",{"files":[fixture.upload(test_server.epub(True),"fixture.epub")],
                                          "category":"ebook"})["id"]
        self.editor=f"{ROOT}/{self.book}"
        self.file=self.public()["files"][0]["id"]

    def fail_with(self,status,*args,**kwargs):
        with self.assertRaises(HTTPError) as raised:
            self.call(*args,**kwargs)
        with raised.exception as error:
            self.assertEqual(error.code,status)
            return json.load(error)["error"]

    def public(self):
        return self.call(f"/api/v1/books/{self.book}")

    def state(self):
        return self.call(self.editor+"/state")

    def change(self,**values):
        self.call(self.editor,{"revision":self.state()["revision"]}|values)
        return self.state()

    def undo(self,state):
        self.call(self.editor+"/undo",{"change":state["undo"]})
        return self.state()

    def progress(self):
        return self.call(f"/api/v1/reading-progress?fileId={self.file}")["items"][0]

    def save_progress(self):
        write=dict(fileId=self.file,kind="narration",resumeMode="listen",percentage=41,
                   editedAt="1970-01-01T00:00:00.000Z",
                   narration=dict(seconds=.41,sectionIndex=0,fragment="a.xhtml#w"))
        result=self.call("/api/v1/reading-progress",{"writes":[write]},"PUT")
        self.assertEqual(result["results"][0]["status"],"saved")
        return self.progress()

    def episode(self,text):
        self.feed="https://podcast.invalid/feed?token=fictional-private"
        with self.lib.db() as db:
            db.execute("UPDATE books SET category='podcast',metadata='{}' WHERE id=?",(self.book,))
            db.execute("INSERT INTO podcast_feeds(url,title,creator,owner) VALUES(?,'Fiktive Sendung','Test',1)",(self.feed,))
            ep=podcasts.episode_metadata(dict(description=text),dict(description="Fiktive Audible-Angabe"))
            db.execute("""INSERT INTO podcast_items(feed,guid,book,show_title,metadata)
                          VALUES(?,'fixture',?,'Fiktive Sendung',?)""",(self.feed,self.book,json.dumps(ep)))

    def refresh(self,text):
        with patch.object(podcasts,"episodes",return_value=(
            "Fiktive Sendung","Test",{"fixture":dict(description=text)},"",False)) as fetch:
            self.assertEqual(self.call(self.editor+"/refresh",{}),dict(checked=1,updated=1))
            fetch.assert_called_once_with(self.feed)
        return self.state()

    def test_only_admin_can_read_or_modify_editor(self):
        self.lib.user("zwei","test-fixture-2")
        token=self.call("/api/v1/auth/login",{"username":"zwei","password":"test-fixture-2"})["accessToken"]
        initial=self.state()
        self.fail_with(401,self.editor+"/state",headers={"Authorization":"Bearer invalid"})
        with patch.object(curation,"infer") as model, patch.object(metadata,"search") as catalogs:
            for path,payload in [(ROOT+"/history",None),(self.editor+"/state",None),
                                 (self.editor,{"title":"Unbefugt"}),(self.editor+"/refresh",{}),
                                 (self.editor+"/summary",{}),(self.editor+"/undo",{"change":1}),
                                 (ROOT+"/search",{"book":self.book,"term":"Fixture","sources":["google"]})]:
                with self.subTest(path=path):
                    self.fail_with(403,path,payload,headers={"Authorization":"Bearer "+token})
            model.assert_not_called()
            catalogs.assert_not_called()
        self.assertEqual(self.state(),initial)

    def test_search_is_read_only_then_fields_history_and_progress_survive_undo(self):
        progress=self.save_progress()
        before=self.state()
        hit=dict(source="google",title=before["fields"]["title"],author=before["fields"]["author"],
                 series="Fiktive Reihe",volume="2")
        with patch.object(metadata,"search",return_value={"matches":[hit]}) as search:
            preview=self.call(ROOT+"/search",dict(book=self.book,term="Fiktives Buch",sources=["google"]))
            search.assert_called_once_with("Fiktives Buch",["google"])
        self.assertEqual({"series","volume"},{v["field"] for v in preview["suggestions"]})
        self.assertEqual(before,self.state())
        self.assertEqual(self.call(ROOT+"/history"),[])
        after=self.change(author="Korrigierte Autorin",series="Fiktive Reihe",volume="2",protected=["series"],
                          fieldSources={"series":"Google Books"})
        self.assertEqual(after["protected"],["series"])
        self.assertEqual(after["sources"]["series"],"Google Books")
        self.assertEqual(self.public()["metadata"]["series"],"Fiktive Reihe")
        self.assertNotIn("_protected",self.public()["metadata"])
        self.assertEqual(self.progress(),progress)
        self.fail_with(400,self.editor,dict(revision=before["revision"],series="Veralteter Stand"))
        self.fail_with(400,self.editor,dict(protected=["arbitraryField"]))
        self.assertEqual(self.state(),after)
        final=self.change(title="Korrigierter Titel")
        history=self.call(ROOT+"/history")
        self.assertEqual([(h["id"],h["canUndo"]) for h in history],[(final["undo"],True),(after["undo"],False)])
        self.fail_with(400,self.editor+"/undo",{"change":after["undo"]})
        restored=self.undo(final)
        self.assertEqual(restored["fields"],after["fields"])
        self.assertEqual(restored["undo"],after["undo"])
        with self.lib.db() as db:
            self.assertEqual(db.execute("SELECT value FROM metadata_corrections WHERE book=? AND field='author'",
                                        (self.book,)).fetchone()[0],"Korrigierte Autorin")
        self.assertEqual(self.undo(restored)["fields"],before["fields"])
        self.assertEqual(self.call(ROOT+"/history"),[])
        with self.lib.db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM metadata_corrections").fetchone())
        self.assertEqual(self.progress(),progress)
        self.assertEqual(self.public()["files"][0]["id"],self.file)

    def test_external_change_blocks_undo_and_limits_history(self):
        for n in range(12):
            latest=self.change(title=f"Fiktive Fassung {n}")
        history=self.call(ROOT+"/history")
        self.assertEqual(len(history),10)
        self.assertEqual(sum(r["canUndo"] for r in history),1)
        with self.lib.db() as db:
            db.execute("UPDATE books SET title='Andere Bearbeitung' WHERE id=?",(self.book,))
        self.fail_with(400,self.editor+"/undo",{"change":latest["undo"]})
        self.assertIsNone(self.state()["undo"])
        self.assertFalse(any(h["canUndo"] for h in self.call(ROOT+"/history")))
        self.assertEqual(self.public()["title"],"Andere Bearbeitung")

    def test_two_role_covers_are_atomic_reversible_and_keep_playback(self):
        def image(role):
            return self.call(f"/api/v1/books/{self.book}/cover?art={role}",raw=True)[2]
        progress=self.save_progress()
        before=self.state()
        first=self.change(covers={"audio":art(128,128),"book":art(128,192)})
        self.assertEqual(set(first["artwork"]),{"audio","book"})
        self.assertEqual(set(first["protected"]),{"audioCover","bookCover"})
        self.assertEqual((image("audio"),image("book")),(picture(128,128),picture(128,192)))
        self.fail_with(400,self.editor,dict(title="Rollback",covers={"audio":art(200,200),"book":dict(data="not-base64")}))
        self.assertEqual(self.state(),first)
        self.fail_with(400,self.editor,dict(covers={"book":dict(url="https://invalid.invalid/unknown")}))
        second=self.change(title="Zwei neue Cover",covers={"audio":art(180,180),"book":art(180,240)})
        self.assertEqual((image("audio"),image("book")),(picture(180,180),picture(180,240)))
        self.assertEqual(len(self.call(ROOT+"/history")),2)
        restored=self.undo(second)
        self.assertEqual(restored["undo"],first["undo"])
        self.assertEqual((image("audio"),image("book")),(picture(128,128),picture(128,192)))
        initial=self.undo(restored)
        self.assertEqual(initial["artwork"],before["artwork"])
        self.assertEqual(initial["fields"],before["fields"])
        self.assertEqual(self.progress(),progress)
        with self.lib.db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM metadata_art_history").fetchone())

    def test_follow_feed_after_locked_edit_and_stale_feed_revision(self):
        self.episode("Ursprüngliche Folge")
        progress=self.save_progress()
        first=self.state()
        self.assertEqual(first["fields"]["description"],"Ursprüngliche Folge")
        self.assertEqual(first["sources"]["description"],"feed")
        self.assertEqual(first["audible"],"Fiktive Audible-Angabe")
        locked=self.change(protected=["description"])
        new=self.refresh("Erneuerte Folge")
        self.assertEqual(new["fields"]["description"],"Ursprüngliche Folge")
        self.assertEqual(new["feed"],"Erneuerte Folge")
        self.fail_with(400,self.editor,dict(revision=locked["revision"],title="Veraltete Bearbeitung"))
        self.change(description="Meine eigene Beschreibung")
        self.refresh("Letzte Version")
        self.assertEqual(self.public()["metadata"]["description"],"Meine eigene Beschreibung")
        released=self.change(followFeed=True)
        self.assertEqual(released["fields"]["description"],"Letzte Version")
        self.assertNotIn("description",released["protected"])
        self.assertEqual(self.refresh("Neue Notizen")["fields"]["description"],"Neue Notizen")
        self.fail_with(400,self.editor,dict(covers={"audio":art(180,180)}))
        self.assertEqual(self.progress(),progress)

    def test_summary_is_opt_in_preview_skips_ads_and_expires_on_feed_change(self):
        text="Fiktiver Inhalt\nWerbung: Werbeprodukt\nWeitere Infos HTTPS://private.invalid/code info@redaktion.invalid"
        self.episode(text)
        path=self.editor+"/summary"
        answer=[dict(field="podcastSummary",value="Eine kurze Zusammenfassung.")]
        with patch.object(curation,"infer",return_value=answer) as model:
            self.fail_with(400,path,{})
            model.assert_not_called()
            with self.lib.db() as db:
                curation.save_config(self.lib,db,curation.config(db)|dict(enabled=True,model="fixture"))
            preview=self.call(path,{})
            self.assertIn("Fiktiver Inhalt",model.call_args.args[2])
            self.assertNotRegex(model.call_args.args[2],r"Werbeprodukt|private\.invalid|fictional-private|redaktion\.invalid")
            self.assertEqual(preview["skipped"],1)
            self.assertEqual(self.state()["fields"]["podcastSummary"],"")
            for bad in ("Werbung: Test","Siehe HTTPS://ad.invalid","Mail info@redaktion.invalid",""):
                model.return_value=[dict(field="podcastSummary",value=bad)]
                self.fail_with(400,path,{})
        change=dict(podcastSummary=preview["text"],summaryBasis=preview["basis"])
        self.change(**change)
        meta=self.public()["metadata"]
        self.assertEqual(meta["description"],text)
        self.assertEqual(meta["podcastSummary"],preview["text"])
        self.assertNotIn("_summaryBasis",meta)
        self.refresh("Anderer Inhalt")
        self.assertEqual(self.public()["metadata"]["podcastSummary"],"")
        self.fail_with(400,self.editor,change)
        self.assertEqual(self.state()["fields"]["description"],"Anderer Inhalt")
