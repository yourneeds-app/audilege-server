"""Fictional Pinchflat feed, local SQLite catalog and synthetic one-second audio only."""
import json
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import test_subscriptions as subs
import podcasts
from server import catalog, revision


FEED = "https://mirror.invalid/rss?key=private-test-key"
MEDIA = "https://mirror.invalid/{}.wav?key=private-media"


class DescriptionTests(unittest.TestCase):
    def test_text_formats(self):
        examples = [
            ("<description>10 &lt; 20 &amp; 30 &gt; 19</description>", "10 < 20 & 30 > 19"),
            ("<description>Teaser</description><c:encoded><![CDATA[<p>Ganz</p><p>genau!</p>]]></c:encoded>",
             "Ganz\n\ngenau!"),
            ('<description><p xmlns="http://www.w3.org/1999/xhtml">Vor <strong>Ort</strong>.</p>'
             '<p>00:05:21 <a href="https://show.invalid/a">Link</a></p></description>',
             "Vor Ort.\n\n00:05:21 Link (https://show.invalid/a)"),
            ("<description><![CDATA[<br> ]]></description><i:summary>00:01 Hallo\n01:20 Ende</i:summary>",
             "00:01 Hallo\n01:20 Ende"),
            ("<m:group><m:description>Medientext</m:description></m:group>", "Medientext"),
            ("<i:subtitle>Untertitel</i:subtitle>", "Untertitel"),
            ('<description><![CDATA[<style>weg</style><script>weg</script><img src="x" onerror="weg">'
             '<a href="javascript:weg">A</a><a href="/relativ">B</a><a href="https://a:b@host">C</a>'
             f'<a href="{FEED}">D</a>{MEDIA.format(1)}]]></description>', "ABCD"),
            ("<description>" + "x" * 8100 + "</description>", "x" * 8000),
        ]
        for body, expected in examples:
            with self.subTest(field=body[:40]):
                item = ET.fromstring(f'<item xmlns:c="content" xmlns:i="itunes" xmlns:m="media">{body}</item>')
                self.assertEqual(podcasts.feed_description(item, (FEED, MEDIA.format(1))), expected)

    def test_sources_and_protection(self):
        audible = {"description": "Audible", "publisher": "Verlag", "audibleAsin": "fiction"}
        base = podcasts.episode_metadata({}, audible)
        self.assertEqual(base["descriptionSource"], "audible")
        notes = "Original" * 500
        data = podcasts.episode_metadata({"description": notes}, None, base)
        self.assertEqual((data["description"], data["descriptionSource"]), (notes, "feed"))
        self.assertEqual(data["audibleDescription"], "Audible")
        self.assertEqual(podcasts.episode_metadata({"description": ""}, {}, data), data)
        for local in ({"description": ""}, {"description": "Datei", "publisher": ""},
                      {"source": "", "description": notes[:2000]},
                      {"source": "editor", "description": "Abgewählt", "_protected": []}):
            visible = podcasts.merge_episode(data, local)
            self.assertEqual(visible["description"], notes)
            self.assertEqual(visible["publisher"], "Verlag")
        for local in ({"description": "", "_protected": ["description"]},
                      {"description": "Eingabe", "source": "editor"}):
            visible = podcasts.merge_episode(data, local)
            self.assertEqual((visible["description"], visible["descriptionSource"]), (local["description"], "manual"))
            self.assertEqual(visible["feedDescription"], notes)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        subs.SubscriptionTest.setUp(self)
        self.fields = {1: "<description>Alt</description>", 2: "<description>Alt</description>"}
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        if url != FEED:
            self.assertIn(url, [MEDIA.format(i) for i in self.fields])
            return subs.Response(self.audio, url, len(self.audio))
        entries = "".join(f'<item><guid>ep-{i}</guid><title>Folge {i}</title>'
                          f'<enclosure url="{MEDIA.format(i)}" type="audio/wav"/>{fields}</item>'
                          for i, fields in self.fields.items())
        return subs.Response(('<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">'
                              '<channel><title>Fiktiver Podcast (YouTube)</title>' + entries + '</channel></rss>').encode(), url)

    def import_all(self):
        return [podcasts.import_episode(self.lib, 1, FEED, item["guid"])["id"]
                for item in podcasts.preview(self.lib, FEED)["episodes"]]

    def test_new_copy_feed_beats_audible_and_is_in_offline_epub(self):
        self.fields = {1: '<description><![CDATA[<p>Test & Ton</p>00:00 Start<br>00:15 Mehr]]></description>'
                       '<itunes:summary>Kurz</itunes:summary>'}
        guid = podcasts.preview(self.lib, FEED)["episodes"][0]["guid"]
        audible = {guid: {"description": "Alternative", "audibleAsin": "test"}}
        with patch("podcasts.audible_podcast", return_value=("", audible)):
            book = podcasts.import_episode(self.lib, 1, FEED, guid)["id"]
        expected = "Test & Ton\n00:00 Start\n00:15 Mehr"
        with self.lib.db() as db:
            folder = db.execute("SELECT folder FROM editions WHERE book=?", (book,)).fetchone()[0]
            row = catalog(db, 1, book)[0]
            self.assertEqual(row["metadata"]["description"], expected)
            self.assertNotIn("private-", json.dumps(row))
            self.assertNotIn("Alternative", json.dumps(row))
            fields = json.loads(db.execute("SELECT metadata FROM podcast_items").fetchone()[0])
            self.assertEqual(fields["audibleDescription"], "Alternative")
        with ZipFile(self.lib.data / "editions" / folder / "book.epub") as copy:
            self.assertEqual(ET.fromstring(copy.read("book.opf")).findtext(".//{*}description"), expected)

    def test_existing_subscription_revisits_known_asin_without_artwork_or_audio(self):
        self.worker.subscribe(FEED, 1)
        self.worker.run_due()
        with self.lib.db() as db:
            feed = db.execute("SELECT * FROM podcast_feeds").fetchone()
            legacy = {"description": "Alt", "tags": "Genre", "audibleAsin": "known"}
            db.execute("UPDATE podcast_items SET metadata=?", (json.dumps(legacy),))
            for title, description in (("Folge 1", "Alt"), ("Folge 2", "Eigene Notiz")):
                local = {"source": "editor", "description": description}
                db.execute("UPDATE books SET metadata=? WHERE title=?", (json.dumps(local), title))
            before = revision(db)
        self.fields = {1: "<description>Neu&nbsp;1</description>", 2: "<itunes:summary>Neu 2</itunes:summary>"}
        self.calls.clear()
        with patch("podcasts.audible_podcast", side_effect=AssertionError):
            self.worker.sync(feed)
            with self.lib.db() as db:
                after = revision(db)
                self.assertNotEqual(before, after)
                first, second = [row["metadata"] for row in catalog(db, 1)]
                self.assertEqual((first["description"], first["descriptionSource"]), ("Neu 1", "feed"))
                self.assertEqual((second["description"], second["descriptionSource"]), ("Eigene Notiz", "manual"))
                self.assertEqual((first["tags"], first["audibleAsin"]), ("Genre", "known"))
                self.assertNotIn("_protected", second)
                self.assertNotIn("_legacyDescription", first)
                saved = json.loads(db.execute("SELECT metadata FROM podcast_items LIMIT 1").fetchone()[0])
                self.assertEqual(saved["_legacyDescription"], "Alt")
                self.assertNotIn("audibleDescription", saved)
            self.worker.sync(feed)
        with self.lib.db() as db:
            self.assertEqual(revision(db), after)
        self.assertEqual(self.calls, [FEED, FEED])

    def test_backfill_once_per_feed_and_safe_explicit_refresh(self):
        first, second = self.import_all()
        with self.lib.db() as db:
            self.worker.schedule_backfill(db)
            queue = db.execute("SELECT value FROM server_settings WHERE key=?", (podcasts.BACKFILL_KEY,)).fetchone()[0]
            self.assertNotIn("private-", queue)
            self.assertEqual(len(json.loads(queue)), 1)
            db.execute("INSERT INTO progress SELECT 1,id,? FROM editions", ('{"percentage":37}',))
        self.fields = {i: f"<description>Stand {i}</description>" for i in range(10, 0, -1)}
        self.calls.clear()
        self.worker.run_due()
        with self.lib.db() as db:
            self.worker.schedule_backfill(db)
            self.assertEqual([r["metadata"]["description"] for r in catalog(db, 1)], ["Stand 1", "Stand 2"])
        self.worker.run_due()
        self.assertEqual(self.calls, [FEED])
        self.fields = {1: "<description/>", 2: "<description>Aktuell</description>"}
        self.assertEqual(podcasts.refresh_descriptions(self.lib, first), {"checked": 2, "updated": 1})
        self.assertEqual(self.calls, [FEED, FEED])
        with self.lib.db() as db:
            self.assertEqual([(r["id"], r["metadata"]["description"], r["readingProgress"]) for r in catalog(db, 1)],
                             [(first, "Stand 1", 37), (second, "Aktuell", 37)])

    def test_failure_retains_text_and_retries_without_disclosing_urls(self):
        first, _ = self.import_all()
        with self.lib.db() as db:
            self.worker.schedule_backfill(db)
        with patch("podcasts.fetch", side_effect=OSError(FEED)):
            with self.assertRaises(ValueError) as error:
                podcasts.refresh_descriptions(self.lib, first)
            self.assertNotIn("private-", str(error.exception))
            self.worker.run_due()
        with self.lib.db() as db:
            self.assertEqual(catalog(db, 1, first)[0]["metadata"]["description"], "Alt")
        self.fields[1] = "<description>Wieder da</description>"
        with patch("podcasts.time", return_value=10**11):
            self.worker.run_due()
        with self.lib.db() as db:
            self.assertEqual(catalog(db, 1, first)[0]["metadata"]["description"], "Wieder da")
        with self.assertRaises(KeyError):
            podcasts.refresh_descriptions(self.lib, -1)
