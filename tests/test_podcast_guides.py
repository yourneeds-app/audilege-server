import json
import socket
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import podcast_guides as guides
import test_subscriptions as subs


class EpisodeGuideTest(unittest.TestCase):
    setUp = subs.SubscriptionTest.setUp
    sync = subs.SubscriptionTest.sync
    copies = subs.SubscriptionTest.copies
    fetch = subs.SubscriptionTest.fetch

    def test_existing_subscription_backfill_offline_copy_and_retention(self):
        url = next(iter(self.feeds))
        self.worker.subscribe(url, 1)
        self.sync(url)
        old = self.copies(url)["Folge 5"][0]
        self.feeds[url].append(6)
        def feed(address):
            if address != url:
                return self.fetch(address)
            items = "".join(f'<item><guid>id-{i}</guid><title>Folge {i}</title>'
                            f'<pubDate>{i:02} Nov 2026 12:00:00 +0100</pubDate>'
                            f'<enclosure url="/{i}.wav" type="audio/wav"/>'
                            f'<podcast:chapters url="/{i}.json" type="application/json+chapters"/>'
                            f'<podcast:transcript url="/{i}.vtt" type="text/vtt" language="de"/></item>'
                            for i in self.feeds[url])
            return subs.Response(('<rss xmlns:podcast="https://podcastindex.org/namespace/1.0"><channel>'
                                  '<title>Testsendung</title>'+items+'</channel></rss>').encode(), url)
        def resource(feed_url, link):
            self.assertEqual(feed_url, url)
            if link.endswith(".json"):
                return '{"chapters":[{"startTime":0.1,"title":"Testkapitel"}]}'
            return "WEBVTT\n\n1\n00:00:00.500 --> 00:00:00.900\nEine <i>Teststelle</i>"
        with patch("podcasts.fetch", side_effect=feed), patch("podcast_guides.fetch_resource", side_effect=resource) as requests:
            self.sync(url)
            self.assertEqual(self.copies(url)["Folge 5"][0], old)
            with self.lib.db() as db:
                payload = json.loads(db.execute("SELECT data FROM podcast_guides WHERE book=?", (old,)).fetchone()[0])
                self.assertEqual(payload["transcript"], [{"start": .5, "text": "Eine Teststelle"}])
                self.assertEqual(payload["chapters"], [{"start": .1, "text": "Testkapitel"}])
                self.assertTrue(subs.catalog(db,1,old)[0]["podcast"]["guide"])
            folder = self.copies(url)["Folge 6"][2]
            with ZipFile(folder/"book.epub") as archive:
                self.assertEqual(json.loads(archive.read("podcast-guide.json")), payload)
            requests.reset_mock()
            self.sync(url)
            requests.assert_not_called()
            self.feeds[url] = list(range(7,12))
            self.sync(url)
            with self.lib.db() as db:
                self.assertFalse(db.execute("SELECT 1 FROM podcast_guides WHERE book=?", (old,)).fetchone())

    def test_parser_keeps_untimed_text_and_recovers_timed_fallback(self):
        rss = ET.fromstring('<item xmlns:p="https://podcastindex.org/namespace/1.0"><p:transcript url="/de" type="text/vtt" language="de"/>'
                            '<p:transcript url="/plain" type="text/plain" language="de"/><p:chapters url="file:///C:/bad" type="application/json"/></item>')
        refs = guides.sources(rss,"https://feed.example/rss","de")
        self.assertIsNone(refs["chapters"])
        with patch("podcast_guides.fetch_resource", side_effect=[OSError(), "Erste Zeile\nZweite Zeile"]):
            rows = json.loads(guides.refreshed("https://feed.example/rss",refs)["data"])["transcript"]
            self.assertEqual(rows, [{"start":None,"text":"Erste Zeile"},{"start":None,"text":"Zweite Zeile"}])
        html = guides.transcript("<p>Hallo &amp; hi</p><script>window.test()</script>", "text/html")
        self.assertEqual(html, [{"start":None,"text":"Hallo & hi"}])
        srt = guides.transcript("1\r\n00:01:02,300 --> 00:01:03,800\r\nDialog", "application/srt")
        self.assertEqual(srt, [{"start":62.3,"text":"Dialog"}])
        self.assertEqual(guides.transcript('{"segments":[{"startTime":2,"body":"Zitat"}]}',"application/json"),
                         [{"start":2,"text":"Zitat"}])

    def test_resources_do_not_follow_feed_links_to_another_lan_origin(self):
        result = [(socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",80))]
        with patch("socket.getaddrinfo",return_value=result), self.assertRaises(ValueError):
            guides.fetch_resource("https://feed.example/rss","http://other.example/secret")


class EpisodeGuideHTTPTest(unittest.TestCase):
    setUp = subs.PodcastCoverTest.setUp
    tearDown = subs.PodcastCoverTest.tearDown
    call = subs.PodcastCoverTest.call

    def test_episode_endpoint_returns_cached_text_without_publisher_url(self):
        with self.lib.db() as db:
            guides.store(db,9,dict(fingerprint="private",data='{"chapters":[],"transcript":[],"language":"en"}',due=300,available=True))
        self.assertEqual(self.call("/api/v1/books/9/podcast-guide"),dict(chapters=[],transcript=[],language="en"))
