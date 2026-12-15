import gzip
import hashlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import sqlite3
import wave
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from abs_history import fetch_history
from books import normalize_epub_xml
from library import Library
import reader_index
from server import Handler, ThreadingHTTPServer, browser_bundle


def epub(audio=False):
    buf=io.BytesIO()
    with ZipFile(buf,"w") as z:
        z.writestr("mimetype","application/epub+zip")
        z.writestr("META-INF/container.xml",'<container><rootfiles><rootfile full-path="base.opf"/></rootfiles></container>')
        extra='<item id="sm" href="a.smil" media-type="application/smil+xml"/><item id="m" href="a.mp3" media-type="audio/mpeg"/>' if audio else ''
        overlay='media-overlay="sm"' if audio else ''
        z.writestr("base.opf",f'<package><metadata><title>Fiktives Testbuch</title><creator>Test</creator></metadata><manifest><item id="s" href="a.xhtml" media-type="application/xhtml+xml" {overlay}/>{extra}</manifest><spine><itemref idref="s"/></spine></package>')
        z.writestr("a.xhtml",'<html xmlns:epub="http://www.idpf.org/2007/ops"><body><p><span id="s" epub:type="storyteller:sentence-span"><span id="w" epub:type="storyteller:word-span">Hallo</span>!</span></p></body></html>')
        if audio:
            z.writestr("a.smil",'<smil><body><par><text src="a.xhtml#w"/><audio src="a.mp3" clipBegin="1s" clipEnd="2s"/></par></body></smil>')
            z.writestr("a.mp3",b"synthetic-range-fixture")
    return buf.getvalue()


class StreamTest(unittest.TestCase):
    def test_browser_ships_canonical_read_along_core(self):
        # Source: yourneeds-app/audilege v0.4.68, app/src/main/assets/reader-sync-core.js
        core = (Path(__file__).resolve().parents[1] / "web/reader-sync-core.js").read_bytes()
        self.assertEqual(hashlib.sha256(core).hexdigest(),
                         "4f336bce946ac1706ba99076ea4649b462ee88434da86f779cff72dc420d2760")
        self.assertEqual(browser_bundle().count(core), 1)

    def test_legacy_entities_preserve_cdata_comments_and_original_encoding(self):
        source="<r><!-- &nbsp; --><![CDATA[&nbsp;]]>&nbsp;&ndash;&amp;&unknown;</r>"
        encoded=b"\xfe\xff"+source.encode("utf-16-be")
        repaired=normalize_epub_xml(encoded)
        self.assertTrue(repaired.startswith(b"\xfe\xff"))
        self.assertEqual(repaired[2:].decode("utf-16-be"),
                         "<r><!-- &nbsp; --><![CDATA[&nbsp;]]>&#160;&#8211;&amp;&unknown;</r>")

    def test_socket_timeout_closes_stream_without_second_response(self):
        for fail_at_headers in (False,True):
            with self.subTest(fail_at_headers=fail_at_headers):
                handler=object.__new__(Handler)
                handler.command="GET"
                handler.headers={"Range":"bytes=1-3"}
                handler.close_connection=False
                handler.respond=Mock(side_effect=TimeoutError if fail_at_headers else None)
                handler.wfile=Mock()
                handler.wfile.write.side_effect=TimeoutError
                handler.output=Mock()
                handler.route=lambda:handler.stream_open(io.BytesIO(b"test"),4,"audio/mpeg")
                handler.handle_api()
                self.assertTrue(handler.close_connection)
                handler.respond.assert_called_once_with(206,"audio/mpeg",3,[
                    ("Accept-Ranges","bytes"),("Content-Security-Policy","sandbox; default-src 'none'"),
                    ("Content-Range","bytes 1-3/4")])
                handler.output.assert_not_called()
                if fail_at_headers:handler.wfile.write.assert_not_called()
                else:handler.wfile.write.assert_called_once_with(b"est")


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.lib=Library(self.temp.name)
        self.lib.user("eins","test-fixture-1")
        self.http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.http.library=self.lib
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
        self.url="http://127.0.0.1:"+str(self.http.server_port)
        self.token=""
        self.token=self.call("/api/v1/auth/login",{"username":"eins","password":"test-fixture-1"})["accessToken"]

    def tearDown(self):
        self.http.shutdown();self.http.server_close();self.thread.join();self.temp.cleanup()

    def call(self,path,data=None,method=None,headers=None,raw=False):
        h={"Authorization":"Bearer "+self.token}
        if data is not None and not isinstance(data,bytes):
            data=json.dumps(data).encode();h["Content-Type"]="application/json"
        req=Request(self.url+path,data,headers=h|(headers or {}),method=method)
        with urlopen(req,timeout=10) as resp:
            if raw:return resp.status,resp.headers,resp.read()
            return json.load(resp)

    def upload(self,content,name):
        return self.call("/web/uploads?name="+quote(name),content)["upload"]

    def test_legacy_xhtml_is_indexed_streamed_and_downloaded_for_linked_epubs(self):
        chapter=(b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
                 b'"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd"><html><body><h1>Fiktives Kapitel</h1>'
                 b'<p>Text&nbsp;&ndash; Ende</p></body></html>')
        root=Path(self.temp.name).resolve()
        source=root/"legacy.epub"
        with ZipFile(io.BytesIO(epub())) as standard, ZipFile(source,"w") as legacy:
            for item in standard.infolist():
                legacy.writestr(item,chapter if item.filename=="a.xhtml" else standard.read(item))
        original=source.read_bytes()
        book=self.lib.import_tracks([(source,source.name)],{"category":"ebook"},link_root=root)
        indexed=self.call(f"/web/editions/{book}")
        self.assertEqual(indexed["sections"][0]["lines"],["Fiktives Kapitel","Text – Ende"])
        file=indexed["fileId"]
        repaired=self.call(f"/api/v1/epub/{book}/file/a.xhtml?fileId={file}",raw=True)[2]
        self.assertIn(b"Text&#160;&#8211; Ende",repaired)
        self.assertNotIn(b"<!DOCTYPE",repaired)
        payload=self.call(f"/api/v1/books/files/{file}/download",raw=True)[2]
        with ZipFile(io.BytesIO(payload)) as downloaded:
            self.assertIsNone(downloaded.testzip())
            self.assertEqual(downloaded.read("a.xhtml"),repaired)
        self.assertEqual(source.read_bytes(),original)

    def test_user_changes_are_private_incremental_and_preserve_unmodified_shelves(self):
        b=self.call("/web/books",{"files":[self.upload(epub(True),"test.epub")],"category":"ebook"})["id"]
        before=self.call("/web/library")
        f=before["books"][0]["files"][0]["id"]
        write={"fileId":f,"kind":"narration","percentage":25,"editedAt":"1970-01-01T00:00:00.000Z",
               "narration":{"seconds":0.25,"sectionIndex":0}}
        self.call("/api/v1/reading-progress",{"writes":[write]},"PUT")
        delta=self.call("/web/library/revision?after="+str(before["personal"]))
        self.assertEqual(delta["revision"],before["revision"])
        self.assertEqual([(b,25)],[(r["id"],r["readingProgress"]) for r in delta["changes"]])
        self.assertNotIn("changes",self.call("/web/library/revision?after="+str(delta["personal"])))
        with self.lib.db() as db:
            db.execute("INSERT OR IGNORE INTO player_items VALUES(1,?,'queue','1')",(b,))
            db.execute("INSERT OR IGNORE INTO player_items VALUES(1,?,'played','1')",(b,))
        latest=self.call("/web/library/revision?after="+str(delta["personal"]))
        self.assertTrue(latest["changes"][0]["played"])
        self.assertEqual(latest["queuePreview"][0]["id"],b)
        self.lib.user("zwei","test-fixture-2")
        self.token=self.call("/api/v1/auth/login",{"username":"zwei","password":"test-fixture-2"})["accessToken"]
        self.assertNotIn("changes",self.call("/web/library/revision?after=0"))

    def test_catalog_page_snapshot_is_consistent_and_scoped_to_account(self):
        for i in range(3):
            self.call("/web/books",{"files":[self.upload(epub(True),f"fixture{i}.epub")],"category":"ebook"})
        def query(page,token=""):
            return self.call("/api/v1/books/query",{"pagination":{"page":page,"size":1},"snapshot":token})
        first=query(0)
        with patch("server.catalog",side_effect=AssertionError("Snapshot should already contain the full list")):
            second=query(1,first["snapshot"])
        self.assertNotEqual(first["items"][0]["id"],second["items"][0]["id"])
        self.lib.user("zwei","test-fixture-2")
        self.token=self.call("/api/v1/auth/login",{"username":"zwei","password":"test-fixture-2"})["accessToken"]
        self.assertNotEqual(first["snapshot"],query(1,first["snapshot"])["snapshot"])

    def test_reader_protocol_ranges_and_conflict(self):
        b=self.call("/web/books",{"files":[self.upload(epub(True),"test.epub")],"category":"ebook"})["id"]
        book=self.call(f"/api/v1/books/{b}");self.assertEqual(book["category"],"audilege")
        f=book["files"][0]["id"]
        index=self.call(f"/web/editions/{b}")
        self.assertTrue(index["sections"][0]["wordTiming"])
        self.assertIn(["Hallo","a.xhtml#w","a.xhtml#s"],index["sections"][0]["tokens"])
        status,h,body=self.call(f"/api/v1/epub/{b}/media-overlay/file/a.mp3?fileId={f}",headers={"Range":"bytes=0-3"},raw=True)
        self.assertEqual((status,body),(206,b"synt"));self.assertTrue(h["Content-Range"].startswith("bytes 0-3/"))
        write={"fileId":f,"kind":"narration","percentage":35,"editedAt":"1970-01-01T00:00:00.000Z","narration":{"fragment":"a.xhtml#w","sectionIndex":0,"seconds":.35}}
        def put():return self.call("/api/v1/reading-progress",{"writes":[write]},"PUT")["results"][0]
        self.assertEqual(put()["status"],"saved")
        self.assertEqual(put()["status"],"superseded")
        self.assertEqual(self.call(f"/api/v1/reading-progress?fileId={f}")["items"][0]["narration"]["seconds"],.35)
        self.assertEqual(self.call("/api/v1/dashboard/scrollers/continue-reading")["books"][0]["id"],b)
        self.assertEqual(self.call("/api/v1/books/query",{"pagination":{"page":0,"size":10}})["total"],1)

    def test_zero_on_reconnect_does_not_replace_a_checkpoint_but_an_explicit_restart_can(self):
        book=self.call("/web/books",{"files":[self.upload(epub(True),"fixture.epub")],"category":"ebook"})["id"]
        edition=self.call(f"/api/v1/books/{book}")["files"][0]["id"]
        route="/api/v1/reading-progress"
        def write(base,seconds,**extras):
            payload=dict(fileId=edition,kind="narration",resumeMode="listen",editedAt=base,percentage=100*(seconds or 0),
                         narration=dict(fragment="a.xhtml#w",sectionIndex=0,seconds=seconds),**extras)
            return self.call(route,{"writes":[payload]},"PUT")["results"][0]
        saved=write("1970-01-01T00:00:00.000Z",.7)["progress"]
        personal=self.call("/web/library")["personal"]
        for value in (0,None):
            rejected=write(saved["updatedAt"],value)
            self.assertEqual(rejected["status"],"superseded")
            self.assertEqual(rejected["progress"],saved)
        self.assertEqual(self.call("/web/library")["personal"],personal)
        rewind=write(saved["updatedAt"],.2)["progress"]
        self.assertEqual(rewind["narration"]["seconds"],.2)
        self.assertEqual(write(saved["updatedAt"],0,explicitSeek=True)["status"],"superseded")
        restart=write(rewind["updatedAt"],0,explicitSeek=True)
        self.assertEqual(restart["status"],"saved")
        restored=self.call(f"{route}?fileId={edition}")["items"][0]
        self.assertEqual(restored["narration"]["seconds"],0)
        self.assertTrue(restored["explicitSeek"])
        self.assertEqual(write(restored["updatedAt"],0)["progress"],restored)
        self.assertNotIn("explicitSeek",write(restored["updatedAt"],.1)["progress"])

    def test_same_clock_tick_and_legacy_text_echo_cannot_revert_another_devices_position(self):
        book=self.call("/web/books",{"files":[self.upload(epub(True),"fixture.epub")],"category":"ebook"})["id"]
        edition=self.call(f"/api/v1/books/{book}")["files"][0]["id"]
        route="/api/v1/reading-progress"
        def put(write):return self.call(route,{"writes":[write]},"PUT")["results"][0]
        first=dict(fileId=edition,kind="narration",percentage=20,editedAt="1970-01-01T00:00:00.000Z",
                   narration=dict(fragment="a.xhtml#w",sectionIndex=0,seconds=.2))
        with patch("library.now",return_value="2026-01-01T00:00:00.000000Z"):
            base=put(first)["progress"]["updatedAt"]
            second=put(dict(first,editedAt=base,percentage=55,narration=dict(seconds=.55)))["progress"]
            self.assertGreater(second["updatedAt"],base)
            self.assertEqual(put(dict(first,editedAt=base))["status"],"superseded")
            text=put(dict(first,kind="text",editedAt=second["updatedAt"],text=dict(page=1,webOffset=15)))["progress"]
            self.assertEqual(text["narration"],second["narration"])
            self.assertGreater(text["text"]["updatedAt"],text["narration"]["updatedAt"])

    def test_android_can_resume_legacy_audio_progress_and_finish(self):
        book=self.call("/web/books",{"files":[self.upload(epub(True),"fixture.epub")],"category":"ebook"})["id"]
        edition=self.call(f"/api/v1/books/{book}")["files"][0]["id"]
        route="/api/v1/reading-progress"
        def read():return self.call(f"{route}?fileId={edition}")["items"][0]
        def write(previous,percent,remaining):
            payload=dict(fileId=edition,kind="narration",resumeMode="listen",editedAt=previous,percentage=percent,
                         narration=dict(fragment="a.xhtml#w",sectionIndex=0,seconds=60-remaining,remainingSeconds=remaining))
            return self.call(route,{"writes":[payload]},"PUT")["results"][0]
        self.assertIsNone(read()["narration"]["remainingSeconds"])
        legacy=write("1970-01-01T00:00:00.000Z",40,36)["progress"]
        del legacy["narration"]["remainingSeconds"]
        with self.lib.db() as db:
            db.execute("UPDATE progress SET data=? WHERE owner=(SELECT id FROM users WHERE name='eins') AND edition=?",
                       (json.dumps(legacy),edition))
        restored=read()
        self.assertIsNone(restored["narration"]["remainingSeconds"])
        self.assertEqual(restored["updatedAt"],legacy["updatedAt"])
        self.assertEqual(restored["narration"]["seconds"],24)
        near_end=write(restored["updatedAt"],95,3)
        self.assertEqual(near_end["status"],"saved")
        self.assertEqual(read()["narration"]["remainingSeconds"],3)
        self.assertEqual(write(near_end["progress"]["updatedAt"],100,0)["status"],"saved")
        self.assertEqual(read()["percentage"],100)
        self.assertEqual(read()["narration"]["remainingSeconds"],0)
        self.assertEqual(write(restored["updatedAt"],95,3)["status"],"superseded")
        self.assertEqual(self.call("/api/v1/dashboard/scrollers/continue-reading")["books"],[])

    def test_bulk_statistics_sync_is_idempotent_and_keeps_archived_activity(self):
        path="/api/v1/user-statistics/sync"
        session=dict(fileId=42,sessionId="fixture-once",title="Fiktive entfernte Folge",sessionType="listen",
                     startedAt="2026-11-25T12:00:00Z",endedAt="2026-11-25T12:00:15Z",durationSeconds=15)
        for _ in range(2):
            result=self.call(path,{"sessions":[session]})
            self.assertEqual(result["accepted"],["fixture-once"])
            self.assertEqual(result["overview"]["audilegeActivities"]["listen"]["days"],{"2026-11-25":15000})
        self.lib.user("zweites-profil","fixture-password")
        other=self.call("/api/v1/auth/login",{"username":"zweites-profil","password":"fixture-password"})["accessToken"]
        self.assertEqual(self.call(path,{"sessions":[]},headers={"Authorization":"Bearer "+other})
                         ["overview"]["audilegeActivities"],{})
        self.assertEqual(self.call("/web/statistics")["events"][0]["title"],"Fiktive entfernte Folge")

    def test_web_and_android_count_completed_books_for_the_same_profile(self):
        book=self.call("/web/books",{"files":[self.upload(epub(),"fixture.epub")],"category":"ebook"})["id"]
        self.call("/web/player",{"book":book,"kind":"played"})
        self.assertEqual(self.call("/web/statistics")["completedBooks"],1)
        self.assertEqual(self.call("/api/v1/user-statistics/sync",{"sessions":[]})["overview"]["completedBooks"],1)
        self.lib.user("other-reader","fixture-password")
        token=self.call("/api/v1/auth/login",{"username":"other-reader","password":"fixture-password"})["accessToken"]
        self.assertEqual(self.call("/web/statistics",headers={"Authorization":"Bearer "+token})["completedBooks"],0)

    def test_reader_compresses_index_and_text_without_changing_byte_ranges(self):
        source=io.BytesIO()
        with ZipFile(io.BytesIO(epub(True))) as original, ZipFile(source,"w") as updated:
            for name in original.namelist():
                data=original.read(name)
                if name=="a.xhtml":
                    data=data.replace(b"</body>",b"<p>"+b"Fiktiver Beispielsatz. "*1200+b"</p></body>")
                updated.writestr(name,data)
        book=self.call("/web/books",{"files":[self.upload(source.getvalue(),"gross.epub")],"category":"ebook"})["id"]
        index=f"/web/editions/{book}"
        chapter=f"/api/v1/epub/{book}/file/a.xhtml"
        for path in (index,chapter):
            plain=self.call(path,raw=True)[2]
            _, headers, compressed=self.call(path,headers={"Accept-Encoding":"gzip, deflate"},raw=True)
            self.assertEqual(headers["Content-Encoding"],"gzip")
            self.assertEqual(headers["Vary"],"Accept-Encoding")
            self.assertEqual(gzip.decompress(compressed),plain)
            self.assertLess(len(compressed),len(plain)//3)
            _, headers, body=self.call(path,headers={"Accept-Encoding":"gzip;q=0.0"},raw=True)
            self.assertIsNone(headers.get("Content-Encoding"))
            self.assertEqual(body,plain)
        status, headers, body=self.call(chapter,headers={"Range":"bytes=2-5","Accept-Encoding":"gzip"},raw=True)
        self.assertEqual((status,body),(206,self.call(chapter,raw=True)[2][2:6]))
        self.assertIsNone(headers.get("Content-Encoding"))

    def test_persistent_reader_manifest_and_chapters(self):
        book=self.call("/web/books",{"files":[self.upload(epub(True),"test.epub")],"category":"ebook"})["id"]
        route=f"/web/editions/{book}"
        with self.lib.db() as db:
            edition,folder=self.lib.edition(db,book,None)
        # A newly imported edition is ready before the first HTTP request.
        self.assertEqual(len(list(folder.glob("reader-v1-*.zip"))),1)
        with patch.object(reader_index,"_representations",side_effect=AssertionError("Unexpected rebuild")):
            manifest=self.call(route+"/manifest")
            legacy=self.call(route)
        self.assertEqual(manifest["fileId"],edition["id"])
        section=legacy["sections"][0]
        self.assertEqual(manifest["sections"],[dict(path=section["path"],name=section["name"],
                          wordTiming=True,cueCount=1,duration=1)])
        path=f"{route}/chapters/0?fileId={edition['id']}&rev={manifest['revision']}"
        _,headers,wire=self.call(path,raw=True,headers={"Accept-Encoding":"gzip"})
        self.assertEqual(headers["Content-Encoding"],"gzip")
        self.assertEqual(headers["Vary"],"Accept-Encoding")
        self.assertEqual(json.loads(gzip.decompress(wire)),section|{"finalAudioCues":[0]})
        for suffix,expected in [("/chapters/1",404),("/chapters/0?rev=stale",409)]:
            with self.assertRaises(HTTPError) as error:self.call(route+suffix)
            self.assertEqual(error.exception.code,expected)
        with self.assertRaises(HTTPError) as error:self.call(path,headers={"Authorization":""})
        self.assertEqual(error.exception.code,401)

    def test_upgrade_builds_one_reader_bundle_and_recovers_corruption(self):
        book=self.call("/web/books",{"files":[self.upload(epub(True),"test.epub")],"category":"ebook"})["id"]
        route=f"/web/editions/{book}"
        with self.lib.db() as db:
            _,folder=self.lib.edition(db,book,None)
        old=self.call(route+"/manifest")
        # Existing catalogs contain index.json; two consecutive sections can share one audio file.
        index=folder/"index.json"
        source=json.loads(index.read_bytes())
        source["sections"].append(source["sections"][0]|{"name":"Zweites Kapitel"})
        index.write_text(json.dumps(source),encoding="utf-8")
        with patch.object(reader_index,"_representations",wraps=reader_index._representations) as build:
            with ThreadPoolExecutor(4) as threads:
                manifests=list(threads.map(self.call,[route+"/manifest"]*4))
            self.assertEqual(build.call_count,1)
        self.assertTrue(all(result==manifests[0] for result in manifests))
        self.assertNotEqual(manifests[0]["revision"],old["revision"])
        self.assertEqual(self.call(route+"/chapters/0")["finalAudioCues"],[])
        self.assertEqual(self.call(route+"/chapters/1")["finalAudioCues"],[0])
        bundle,=folder.glob("reader-v1-*.zip")
        bundle.write_bytes(b"corrupt cached archive")
        self.assertEqual(self.call(route+"/manifest"),manifests[0])
        with ZipFile(bundle) as repaired:self.assertIsNone(repaired.testzip())

    def test_conversion_switches_only_after_success(self):
        bid=self.call("/web/books",{"files":[self.upload(epub(),"test.epub")],"category":"ebook"})["id"]
        f=self.call(f"/web/editions/{bid}")["fileId"]
        original=self.call(f"/api/v1/books/files/{f}/download",raw=True)[2]
        def enqueue():return self.call("/web/align",{"book":bid,"files":[self.upload(b"fixture","001.mp3")],"language":"de"})
        enqueue()
        with self.assertRaises(HTTPError) as ctx:enqueue()
        self.assertEqual(ctx.exception.code,409)
        shelf=lambda:self.call("/web/library")["books"]
        self.assertEqual([b["category"] for b in shelf()],["ebook"])
        with self.lib.db() as db:
            db.execute("UPDATE jobs SET state='failed'")
        self.assertEqual(shelf()[0]["category"],"ebook")
        enqueue()
        from books import index_epub
        folder=Path(self.temp.name)/"editions"/"converted";folder.mkdir()
        (folder/"book.epub").write_bytes(epub(True))
        info=index_epub(folder/"book.epub",folder)
        self.lib.publish(folder,bid,"audilege",info,2)
        self.assertEqual([(b["id"],b["category"]) for b in shelf()],[(bid,"audilege")])
        self.assertEqual(self.call(f"/api/v1/books/files/{f}/download",raw=True)[2],original)

    def test_retry_uses_existing_inputs_and_guards_job_state(self):
        bid=self.call("/web/books",{"files":[self.upload(epub(),"test.epub")],"category":"ebook"})["id"]
        self.call("/web/align",{"book":bid,"files":[self.upload(b"fixture","001.mp3")],"language":"de"})
        with self.lib.db() as db:
            db.execute("UPDATE jobs SET state='failed', source_edition=NULL")
            row=db.execute("SELECT * FROM jobs").fetchone()
        with self.assertRaises(KeyError):self.lib.retry_job(row["owner"]+1,row["id"])
        self.call(f"/web/jobs/{row['id']}/retry",{})
        with self.assertRaises(HTTPError):self.call(f"/web/jobs/{row['id']}/retry",{})
        with self.lib.db() as db:
            self.assertEqual(tuple(db.execute("SELECT folder,state FROM jobs").fetchone()),(row["folder"],"waiting"))
            db.execute("UPDATE jobs SET state='failed', source_edition=-1")
        with self.assertRaises(HTTPError):self.call(f"/web/jobs/{row['id']}/retry",{})
        from library import worker_failure
        log=self.lib.data/"jobs"/row["folder"]/"worker.log"
        log.write_text("Bus error (core dumped)\nrm: Permission denied\n")
        self.assertIn("SIGBUS",worker_failure(log,135))

    def test_zero_length_word_does_not_discard_valid_audio(self):
        from books import index_epub
        with ZipFile(io.BytesIO(epub(True))) as original:
            entries={name:original.read(name) for name in original.namelist()}
        source=Path(self.temp.name)/"timings.epub"
        def index(cue):
            with ZipFile(source,"w") as z:
                for name,data in entries.items():
                    if name=="a.smil":data=data.replace(b"</body>",cue+b"</body>")
                    z.writestr(name,data)
            return index_epub(source,Path(self.temp.name)/"index")["sections"][0]
        point=b'<par><text src="a.xhtml#w"/><audio src="a.mp3" clipBegin="211.08s" clipEnd="211.08s"/></par>'
        chapter=index(point)
        self.assertEqual(len(chapter["cues"]),1)
        self.assertIn(["Hallo","a.xhtml#w","a.xhtml#s"],chapter["tokens"])
        with self.assertRaises(ValueError):index(point.replace(b'clipEnd="211.08s"',b'clipEnd="210s"'))
        with self.assertRaises(ValueError):index(point.replace(b'a.mp3',b'missing.mp3'))

    def test_existing_audio_and_ebook_merge_and_podcast_stays_separate(self):
        wav=io.BytesIO()
        with wave.open(wav,"wb") as f:
            f.setparams((1,2,8000,0,"NONE","not compressed"));f.writeframes(bytes(16000))
        def add(kind,name,data):
            return self.call("/web/books",{"files":[self.upload(data,name)],"category":kind})["id"]
        book=add("ebook","fixture.epub",epub())
        # A PNG embedded in the audio and manually assigned role covers must survive pairing.
        from unittest.mock import patch
        import base64
        png=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jNuUAAAAASUVORK5CYII=")
        with patch("books.probe",return_value={"format":{"duration":"1","tags":{}},"streams":[{"codec_type":"audio"}],"picture":png}):
            audio=add("audio","A.wav",wav.getvalue())
        book_art=(Path(__file__).resolve().parents[1]/"web/icon.webp").read_bytes()
        audio_art=(Path(__file__).resolve().parents[1]/"web/audilege.webp").read_bytes()
        with self.lib.db() as db:
            db.executemany("INSERT INTO role_covers VALUES(?,?,?,?)",[(book,"book","image/webp",book_art),(audio,"audio","image/webp",audio_art)])
            db.execute("UPDATE books SET title=? WHERE id=?",("Vol 14 - Fiktiver Titel (Ein Beispiel-Krimi 14)",audio))
        self.assertEqual(self.call(f"/api/v1/books/{audio}")["title"],"Fiktiver Titel")
        with self.assertRaises(HTTPError) as no_audio:
            self.call(f"/api/v1/books/{book}/cover?medium=audio&strict=true",raw=True)
        self.assertEqual(no_audio.exception.code,404)
        podcast=add("podcast","P.wav",wav.getvalue())
        self.call("/web/align",{"book":book,"companion":audio,"files":[],"language":"de"})
        with self.assertRaises(HTTPError):
            self.call("/web/align",{"book":audio,"companion":book,"files":[],"language":"de"})
        shelf=lambda:{item["id"]:item["category"] for item in self.call("/web/library")["books"]}
        self.assertEqual(shelf(),{book:"ebook",audio:"audio",podcast:"podcast"})
        from books import index_epub
        folder=self.lib.data/"editions"/"test-result";folder.mkdir()
        (folder/"book.epub").write_bytes(epub(True))
        self.lib.publish(folder,book,"audilege",index_epub(folder/"book.epub",folder),1)
        self.assertEqual(shelf(),{book:"audilege",podcast:"podcast"})
        def art(role):
            return self.call(f"/api/v1/books/{book}/cover?art={role}",raw=True)[2]
        self.assertEqual((art("book"),art("audio")),(book_art,audio_art))
        self.assertEqual(self.call(f"/api/v1/books/{book}/cover?medium=audio&strict=true",raw=True)[2],audio_art)
        self.call(f"/web/admin/metadata/{book}",{"title":"Fiktiver Titel","resetRole":"audio"})
        self.assertEqual((art("book"),art("audio")),(book_art,png))
        self.assertEqual(self.call(f"/api/v1/books/{book}/cover?medium=audio&strict=true",raw=True)[2],png)
        import maintenance
        with self.lib.db() as db:maintenance.retention(self.lib,db,{"job":1,"action":"trash","confirmed":True})
        self.assertEqual((art("book"),art("audio")),(book_art,png))
        old_audio=self.call(f"/api/v1/books/{audio}")
        self.assertEqual(old_audio["id"],audio)
        self.assertEqual(old_audio["readAlongBookId"],book)

    def test_abs_import_preview_repeat_profile_and_rollback(self):
        one={"id":"s-1","libraryItemId":"b","displayTitle":"Das Testbuch","date":"2024-03-31","timeListening":43}
        p={"libraryItemId":"b","progress":.2,"ebookProgress":.5,"isFinished":False,"lastUpdate":10}
        payload=fetch_history("https://abs.example",lambda path:{"sessions":[one],"page":0,"total":1} if "listening-sessions" in path else {"mediaProgress":[p]})
        preview=self.call("/web/abs/preview",payload);self.assertEqual(preview["addedSeconds"],43)
        self.assertFalse(self.call("/web/statistics")["days"])
        self.assertEqual(self.call("/web/abs/import",payload)["newSessions"],1)
        self.assertEqual(self.call("/web/abs/import",payload)["addedSeconds"],0)
        self.assertEqual(self.call("/web/statistics")["positions"][0]["ebook"],.5)
        wrong=dict(payload,sessions=[one,dict(one,id="s-2",timeListening=-1)])
        with self.assertRaises(HTTPError):self.call("/web/abs/import",wrong)
        self.assertEqual(self.call("/web/statistics")["days"],{"2024-03-31":43})
        self.lib.user("zwei","test-fixture-2")
        self.token=self.call("/api/v1/auth/login",{"username":"zwei","password":"test-fixture-2"})["accessToken"]
        self.assertFalse(self.call("/web/statistics")["days"])

    def test_abs_multiple_pages(self):
        rows=[{"id":str(i),"libraryItemId":"book","startedAt":10000,"timeListening":2} for i in range(151)]
        def get(path):
            if "progress" in path:return {"mediaProgress":[]}
            page=int(path.split("page=")[1])
            return {"total":151,"page":page,"sessions":rows[page*100:(page+1)*100]}
        self.assertEqual(len(fetch_history("https://abs.example",get)["sessions"]),151)

    def test_finished_abs_import_upgrade_choices_and_manual_override(self):
        def book(title):
            with self.lib.db() as db:
                bid=db.execute("INSERT INTO books(title,author,metadata,category) VALUES(?,'Fixture Author','{}','audio')",(title,)).lastrowid
                edition=db.execute("INSERT INTO editions(book,folder) VALUES(?,?)",(bid,str(bid))).lastrowid
                db.execute("UPDATE books SET edition=? WHERE id=?",(edition,bid))
                return bid
        def finished():
            return {b["id"] for b in self.call("/web/library")["books"] if b["played"]}
        one=book("Vol 01 - Fictional night")
        source="https://abs.test"
        session={"id":"s","libraryItemId":"a","displayTitle":"Fictional night (Ungekürzt)","timeListening":70,"date":"2026-01-01"}
        payload={"format":"audilege-abs-1","server":source,"sessions":[session],"mediaProgress":[
            {"libraryItemId":"a","progress":1,"isFinished":True,"lastUpdate":4},
            {"libraryItemId":"b","title":"Later","progress":1,"isFinished":True},
            {"libraryItemId":"p","episodeId":"e","title":"Later","isFinished":True},
            {"libraryItemId":"c","title":"Unfinished","progress":.99,"isFinished":False}]}
        self.call("/web/abs/preview",payload)
        self.assertFalse(finished())
        self.call("/web/abs/import",payload)
        self.assertEqual(finished(),{one})
        with self.lib.db() as db:
            db.execute("DELETE FROM abs_matches")
            db.execute("DELETE FROM player_items")
        Library(self.lib.data)  # existing imports are backfilled on upgrade
        self.assertEqual(finished(),{one})
        self.call("/web/player",{"book":one,"kind":"played","remove":True})
        self.call("/web/abs/import",payload)
        self.assertFalse(finished())
        two=book("Later")
        self.assertEqual(finished(),{two})
        other=book("Later")
        self.assertFalse(finished())
        positions={p["book"]:p for p in self.call("/web/statistics")["positions"]}
        self.assertEqual((positions["b"]["matchStatus"],positions["p"]["matchStatus"]),("ambiguous",None))
        selection={"source":source,"book":"b","target":other}
        self.call("/web/abs/match",selection)
        self.call("/web/abs/import",payload)
        self.assertEqual(finished(),{other})
        stats=self.call("/web/statistics")
        self.assertEqual({p["book"]:p["matchedBookId"] for p in stats["positions"]}["b"],other)
        self.assertIn("orbit:"+str(one),stats["activities"]["listen"]["books"])
        # A newer ABS correction revokes only its own mark; replaying the old export cannot restore it.
        correction={**payload,"mediaProgress":[{"libraryItemId":"b","title":"Later","isFinished":False,"lastUpdate":10}]}
        self.call("/web/abs/import",correction)
        self.call("/web/abs/import",payload)
        self.assertFalse(finished())
        self.lib.user("zwei","test-fixture-2")
        self.token=self.call("/api/v1/auth/login",{"username":"zwei","password":"test-fixture-2"})["accessToken"]
        self.assertFalse(finished())
        with self.assertRaises(HTTPError):self.call("/web/abs/match",selection|{"book":"a"})


if __name__=="__main__":
    unittest.main()
