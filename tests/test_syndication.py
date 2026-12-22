#!/usr/bin/env python3
"""Offline tests: syndication fallback channel (local patch 2026-12-19).

Network is mocked at http_json/http_get; payloads mirror the public
cdn.syndication.twimg.com/tweet-result shape. Run:
  python3 -m unittest tests.test_syndication -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "xkit.py")


def load_xkit():
    spec = importlib.util.spec_from_file_location("xkit_synd_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


x = load_xkit()

PAYLOAD = {
    "id_str": "2133782054869344612",
    "text": "hello https://t.co/abc123",
    "created_at": "Fri Dec 18 04:31:00 +0000 2026",
    "favorite_count": 19,
    "conversation_count": 9,
    "lang": "zh",
    "user": {"screen_name": "hgg1668", "name": "HGG"},
    "entities": {"urls": [{"url": "https://t.co/abc123",
                            "expanded_url": "https://github.com/nyanshiba/muse-tan"}]},
    "mediaDetails": [{"type": "photo",
                      "media_url_https": "https://pbs.twimg.com/media/X.jpg"}],
    "quoted_tweet": {
        "id_str": "2133000000000000000", "text": "quoted body",
        "favorite_count": 5, "user": {"screen_name": "alice"},
    },
}


class SyndicationTest(unittest.TestCase):
    def test_status_mapping(self):
        s = x._syndication_status(PAYLOAD)
        self.assertEqual(s["author"]["screen_name"], "hgg1668")
        self.assertIn("https://github.com/nyanshiba/muse-tan", s["text"])
        self.assertEqual(s["likes"], 19)
        self.assertEqual(s["replies"], 9)
        self.assertEqual(s["media"]["photos"][0]["url"],
                         "https://pbs.twimg.com/media/X.jpg")
        self.assertEqual(s["quote"]["author"]["screen_name"], "alice")
        line = x.status_line(s)
        self.assertIn("<untrusted_post>", line)

    def test_read_falls_back_to_syndication(self):
        def fake_json(url, timeout=30, **kw):
            if "syndication" in url:
                return PAYLOAD
            raise OSError("fxembed down")
        with mock.patch.object(x, "http_json", side_effect=fake_json):
            s, channel, errs = x._read_one("2133782054869344612", "hgg1668")
        self.assertEqual(channel, "syndication")
        self.assertEqual(s["id"], "2133782054869344612")
        self.assertTrue(any("fxembed" in e for e in errs))

    def test_fxembed_success_skips_syndication(self):
        def fake_json(url, timeout=30, **kw):
            self.assertNotIn("syndication", url)
            return {"status": {"id": "1", "text": "ok",
                               "author": {"screen_name": "a"}}}
        with mock.patch.object(x, "http_json", side_effect=fake_json):
            s, channel, _ = x._read_one("1", "a")
        self.assertEqual(channel, "fxembed-v2-status")

    def test_disabled_by_env(self):
        with mock.patch.dict(os.environ, {"XKIT_SYNDICATION": "0"}):
            self.assertIsNone(x._syndication_fetch("2133782054869344612"))

    def test_tombstone_and_403_fail_clean(self):
        with mock.patch.object(x, "http_json",
                               return_value={"__typename": "TweetTombstone"}):
            self.assertIsNone(x._syndication_fetch("123"))
        with mock.patch.object(x, "http_json",
                               side_effect=OSError("HTTP Error 403")):
            s, channel, errs = x._read_one("123", "a")
        self.assertIsNone(s)
        self.assertTrue(any("syndication" in e for e in errs))

    def test_article_full_text_from_blocks(self):
        blocks = [{"text": "Title line"}, {"text": "Body " * 80}]
        html = '<script>{"content_state":{"blocks":' + json.dumps(blocks) + "}}</script>"
        full = x._article_full_text(html)
        self.assertIn("Title line", full)
        self.assertGreater(len(full), 200)

    def test_thread_parent_walk(self):
        child = dict(PAYLOAD, id_str="2000000000000000002",
                     in_reply_to_status_id_str="2000000000000000001",
                     in_reply_to_screen_name="hgg1668")
        parent = dict(PAYLOAD, id_str="2000000000000000001")
        pages = {"2000000000000000002": child, "2000000000000000001": parent}
        with mock.patch.object(x, "_syndication_fetch",
                               side_effect=lambda tid: pages.get(tid)), \
             mock.patch.object(x, "_x_page_html", return_value=""):
            chain = x._thread_syndication("2000000000000000002", 10)
        self.assertEqual([s["id"] for s in chain],
                         ["2000000000000000001", "2000000000000000002"])


if __name__ == "__main__":
    unittest.main()
