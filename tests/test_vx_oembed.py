#!/usr/bin/env python3
"""Offline tests: vxTwitter + oEmbed read fallback legs (local patch
2026-12-22). Network is mocked at http_json; payloads mirror the
public api.vxtwitter.com / publish.x.com shapes measured 2026-12-22.
Run: python3 -m unittest tests.test_vx_oembed -v
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "xkit.py")


def load_xkit():
    spec = importlib.util.spec_from_file_location("xkit_vx_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


x = load_xkit()

TID = "2132469842816966902"
VX_PAYLOAD = {
    "tweetID": TID,
    "text": "hello vx https://github.com/example/repo?api_key=should-strip",
    "date": "Mon Dec 14 13:36:44 +0000 2026",
    "likes": 521, "retweets": 69, "replies": 59,
    "lang": "zh",
    "user_screen_name": "fzc8848848", "user_name": "Zichao",
    "media_extended": [
        {"type": "image", "url": "https://pbs.twimg.com/media/A.jpg"},
        {"type": "video", "url": "https://video.twimg.com/vid/B.mp4"},
        {"type": "image", "url": "https://evil.example.com/x.jpg"},
    ],
    "mediaURLs": ["https://pbs.twimg.com/media/A.jpg"],
    "qrt": {"tweetID": "2132000000000000000", "text": "quoted body",
            "likes": 3, "user_screen_name": "alice"},
    "replyingToID": "2131000000000000000", "replyingTo": "bob",
    "article": None,
}
OEMBED_PAYLOAD = {
    "url": f"https://x.com/fzc8848848/status/{TID}",
    "author_name": "Zichao",
    "author_url": "https://x.com/fzc8848848",
    "html": ('<blockquote class="twitter-tweet"><p lang="zh" dir="ltr">'
             '第一行<br><br>第二行 &amp; 截断…</p>&mdash; Zichao '
             '(@fzc8848848) <a href="https://x.com/fzc8848848/status/'
             f'{TID}">December 14, 2026</a></blockquote>\n'
             '<script async src="https://platform.x.com/widgets.js">'
             '</script>'),
    "type": "rich", "provider_name": "X",
}


def chain_fake(vx=None, oembed=None):
    """http_json fake: FxEmbed + syndication always down."""
    def fake_json(url, timeout=30, **kw):
        if "vxtwitter" in url:
            if isinstance(vx, Exception):
                raise vx
            return vx
        if "publish.x.com" in url:
            if isinstance(oembed, Exception):
                raise oembed
            return oembed
        raise OSError("channel down")
    return fake_json


class VxTwitterTest(unittest.TestCase):
    def test_status_mapping(self):
        s = x._vx_status(VX_PAYLOAD, TID)
        self.assertEqual(s["author"]["screen_name"], "fzc8848848")
        self.assertEqual(s["likes"], 521)
        self.assertEqual(s["reposts"], 69)
        self.assertEqual(s["replies"], 59)
        self.assertEqual([p["url"] for p in s["media"]["photos"]],
                         ["https://pbs.twimg.com/media/A.jpg"])
        self.assertEqual([v["url"] for v in s["media"]["videos"]],
                         ["https://video.twimg.com/vid/B.mp4"])
        self.assertEqual(s["quote"]["author"]["screen_name"], "alice")
        self.assertEqual(s["replying_to"]["status"], "2131000000000000000")
        self.assertIn("可能截断", s["_xkit_note"])
        line = x.status_line(s)
        self.assertIn("<untrusted_post>", line)
        # external link listing strips sensitive params
        links = x.external_links(s["text"])
        self.assertEqual(links, ["https://github.com/example/repo"])

    def test_malformed_payloads_fail_clean(self):
        self.assertIsNone(x._vx_status(None, TID))
        self.assertIsNone(x._vx_status("nope", TID))
        self.assertIsNone(x._vx_status({}, TID))
        self.assertIsNone(x._vx_status(dict(VX_PAYLOAD, tweetID="999"), TID))
        # empty text with media = pure-media post, still readable
        s = x._vx_status(dict(VX_PAYLOAD, text=""), TID)
        self.assertIn("纯媒体", s["text"])
        self.assertIsNone(x._vx_status(
            dict(VX_PAYLOAD, text="", media_extended=[], mediaURLs=[]), TID))

    def test_article_text_preferred_when_longer(self):
        p = dict(VX_PAYLOAD, text="short",
                 article={"title": "标题", "preview_text": "长" * 300})
        s = x._vx_status(p, TID)
        self.assertIn("标题", s["text"])
        self.assertGreater(len(s["text"]), 300)


class OEmbedTest(unittest.TestCase):
    def test_text_extraction_and_truncation_note(self):
        with mock.patch.object(x, "http_json", return_value=OEMBED_PAYLOAD):
            s = x._read_oembed(TID, "fzc8848848")
        self.assertEqual(s["author"]["screen_name"], "fzc8848848")
        self.assertIn("第一行\n\n第二行 & 截断…", s["text"])
        self.assertNotIn("widgets.js", s["text"])
        self.assertNotIn("December", s["text"])
        self.assertIn("可能截断", s["_xkit_note"])
        self.assertIsNone(s["likes"])  # unknown, not fake zero

    def test_malformed_fails_clean(self):
        for bad in (None, "x", {}, {"html": ""}, {"html": "<p></p>"},
                    {"html": 42}):
            with mock.patch.object(x, "http_json", return_value=bad):
                self.assertIsNone(x._read_oembed(TID, "a"))
        with mock.patch.object(x, "http_json",
                               side_effect=OSError("HTTP Error 404")):
            self.assertIsNone(x._read_oembed(TID, "a"))


class ChainTest(unittest.TestCase):
    def test_fx_and_syndication_down_falls_to_vxtwitter(self):
        with mock.patch.object(x, "http_json",
                               side_effect=chain_fake(vx=VX_PAYLOAD)):
            s, channel, errs = x._read_one(TID, "fzc8848848")
        self.assertEqual(channel, "vxtwitter")
        self.assertEqual(s["id"], TID)
        self.assertTrue(any("syndication" in e for e in errs))

    def test_vx_malformed_and_404_fall_to_oembed(self):
        for vx in ({"bogus": True}, OSError("HTTP Error 404")):
            with mock.patch.object(
                    x, "http_json",
                    side_effect=chain_fake(vx=vx, oembed=OEMBED_PAYLOAD)):
                s, channel, errs = x._read_one(TID, "fzc8848848")
            self.assertEqual(channel, "oembed")
            self.assertTrue(any("vxtwitter" in e for e in errs))

    def test_switches_disable_legs(self):
        with mock.patch.dict(os.environ, {"XKIT_VXTWITTER": "0"}), \
             mock.patch.object(x, "http_json",
                               side_effect=chain_fake(vx=VX_PAYLOAD,
                                                      oembed=OEMBED_PAYLOAD)):
            s, channel, _ = x._read_one(TID, "fzc8848848")
        self.assertEqual(channel, "oembed")
        with mock.patch.dict(os.environ, {"XKIT_VXTWITTER": "0",
                                          "XKIT_OEMBED": "0"}), \
             mock.patch.object(x, "http_json",
                               side_effect=chain_fake(vx=VX_PAYLOAD,
                                                      oembed=OEMBED_PAYLOAD)):
            s, channel, errs = x._read_one(TID, "fzc8848848")
        self.assertIsNone(s)
        self.assertIsNone(channel)

    def test_vx_uses_tool_user_agent(self):
        # vxTwitter's edge 403s browser UAs (measured 2026-12-22).
        seen = {}

        def fake_json(url, timeout=30, **kw):
            seen.update(kw)
            return VX_PAYLOAD
        with mock.patch.object(x, "http_json", side_effect=fake_json):
            s = x._read_vxtwitter(TID)
        self.assertIsNotNone(s)
        self.assertIn("muse-xkit", seen.get("ua") or "")
        self.assertNotIn("Mozilla", seen.get("ua") or "")

    def test_fxembed_success_skips_new_legs(self):
        def fake_json(url, timeout=30, **kw):
            self.assertNotIn("vxtwitter", url)
            self.assertNotIn("publish.x.com", url)
            return {"status": {"id": TID, "text": "ok",
                               "author": {"screen_name": "a"}}}
        with mock.patch.object(x, "http_json", side_effect=fake_json):
            s, channel, _ = x._read_one(TID, "a")
        self.assertEqual(channel, "fxembed-v2-status")

    def test_json_envelope_channel_vxtwitter(self):
        class Args:
            cmd = "read"
            url = f"https://x.com/fzc8848848/status/{TID}"
            json = True
            fn = staticmethod(x.cmd_read)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(x, "http_json",
                               side_effect=chain_fake(vx=VX_PAYLOAD)), \
             contextlib.redirect_stdout(out), \
             contextlib.redirect_stderr(err):
            x._run_json(Args())
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["channel"], "vxtwitter")
        self.assertIn("channel=vxtwitter", err.getvalue())


class QaRegressionTest(unittest.TestCase):
    def test_vx_malformed_media_ignored_not_crash(self):
        for bad in (123, True, "x", {"a": 1}):
            vx = dict(VX_PAYLOAD, media_extended=bad)
            with mock.patch.object(
                    x, "http_json",
                    side_effect=chain_fake(vx=vx, oembed=OEMBED_PAYLOAD)):
                s, channel, _ = x._read_one(TID, "fzc8848848")
            # malformed media field is ignored; the leg still succeeds
            # and never crashes the chain
            self.assertEqual(channel, "vxtwitter", repr(bad))
        vx = dict(VX_PAYLOAD, mediaURLs=123)
        with mock.patch.object(
                x, "http_json",
                side_effect=chain_fake(vx=vx, oembed=OEMBED_PAYLOAD)):
            s, channel, _ = x._read_one(TID, "fzc8848848")
        self.assertEqual(channel, "vxtwitter")

    def test_oembed_identity_check(self):
        bad = dict(OEMBED_PAYLOAD,
                   url="https://x.com/mallory/status/9999999999999999999",
                   author_url="https://evil.example/x.com/mallory")
        with mock.patch.object(x, "http_json", return_value=bad):
            self.assertIsNone(x._read_oembed(TID, "fzc8848848"))
        no_author = dict(OEMBED_PAYLOAD)
        del no_author["author_url"]
        with mock.patch.object(x, "http_json", return_value=no_author):
            s = x._read_oembed(TID, "wronghandle")
        self.assertEqual(s["author"]["screen_name"], "?")

    def test_oembed_hostile_html_bounded(self):
        import time as _t
        t0 = _t.time()
        self.assertEqual(x._oembed_text("<p>" * 20000), "")
        self.assertLess(_t.time() - t0, 2)
        html = ('<script><p>evil</p></script>'
                '<blockquote><p>real<br class="x">line '
                '<a href="https://github.com/a/b">repo</a></p></blockquote>')
        text = x._oembed_text(html)
        self.assertIn("real", text)
        self.assertNotIn("evil", text)
        self.assertIn("https://github.com/a/b", text)

    def test_caps_and_clamps(self):
        p = dict(VX_PAYLOAD, likes=-999, retweets=10 ** 60,
                 media_extended=[{"type": "image",
                                  "url": f"https://pbs.twimg.com/m/{i}.jpg"}
                                 for i in range(200)],
                 replyingToID="9" * 100)
        s = x._vx_status(p, TID)
        self.assertEqual(s["likes"], 0)
        self.assertEqual(s["reposts"], 10 ** 12)
        self.assertLessEqual(len(s["media"]["photos"]), 32)
        self.assertNotIn("replying_to", s)
        self.assertIsNone(s["bookmarks"])

    def test_structured_urls_cleaned(self):
        text = ("see https://github.com/a/b?api_key=SECRET "
                "http://169.254.169.254/latest/meta-data/ "
                "https://user:pass@evil.example/x#access_token=SECRET "
                f"https://x.com/fzc8848848/status/{TID}?t=abc")
        urls = x._structured_data("read", text)["urls"]
        joined = " ".join(urls)
        self.assertNotIn("SECRET", joined)
        self.assertNotIn("169.254", joined)
        self.assertNotIn("user:pass", joined)
        self.assertIn(f"https://x.com/fzc8848848/status/{TID}", urls)

    def test_disabled_err_wording(self):
        with mock.patch.dict(os.environ, {"XKIT_VXTWITTER": "0",
                                          "XKIT_OEMBED": "0",
                                          "XKIT_SYNDICATION": "0"}), \
             mock.patch.object(x, "http_json",
                               side_effect=chain_fake(vx=VX_PAYLOAD)):
            s, channel, errs = x._read_one(TID, "a")
        self.assertIsNone(s)
        self.assertTrue(any("vxtwitter: disabled" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
