import hashlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mirrors

DATA = b"PK\x03\x04" + b"example" * 20000
VERSION = {"version": "1.0", "buildVersion": "1", "downloadURL": "https://github.com/example/app/releases/download/v1/Test.ipa",
           "size": len(DATA), "sha256": hashlib.sha256(DATA).hexdigest()}
PROVIDERS = list(mirrors.PROVIDERS)
NOW = 1000000

class Response(io.BytesIO):
    def __init__(self, data, status, headers):
        super().__init__(data)
        self.status, self.headers = status, headers

class MirrorTests(unittest.TestCase):
    def test_complete_hash_and_range_validation(self):
        url = mirrors.mirror_url(PROVIDERS[0], VERSION["downloadURL"])
        with patch.object(mirrors, "request", return_value=Response(DATA, 200, {"Content-Length": str(len(DATA))})):
            samples = mirrors.verify(url, VERSION)
        self.assertEqual(samples, [hashlib.sha256(DATA[:mirrors.SAMPLE]).hexdigest(),
                                   hashlib.sha256(DATA[-mirrors.SAMPLE:]).hexdigest()])
        with patch.object(mirrors, "request", return_value=Response(DATA[:-1]+b"x", 200, {})):
            with self.assertRaises(ValueError):
                mirrors.verify(url, VERSION)
        def ranged(url, header):
            start, end = map(int, header.removeprefix("bytes=").split("-"))
            return Response(DATA[start:end+1], 206, {"Content-Range": f"bytes {start}-{end}/{len(DATA)}"})
        with patch.object(mirrors, "request", side_effect=ranged):
            mirrors.probe(url, len(DATA), samples)
            with self.assertRaises(ValueError):
                mirrors.probe(url, len(DATA), ["incorrect", "incorrect"])
        with patch.object(mirrors, "request", return_value=Response(b"html", 200, {})):
            with self.assertRaises(ValueError):
                mirrors.probe(url, len(DATA))

    def test_rank_and_stable_reuse(self):
        def probe(url, size, expected=None):
            return 0.1 if PROVIDERS[1] in url else 0.5
        with patch.object(mirrors, "probe", side_effect=probe), patch.object(mirrors, "verify", return_value=["a","b"]) as check:
            url, state = mirrors.select(VERSION, None, PROVIDERS, NOW)
            self.assertTrue(url.startswith("https://"+PROVIDERS[1]+"/"))
            self.assertEqual(check.call_count, 1)
            self.assertEqual(mirrors.select(VERSION, state, PROVIDERS, NOW+1800), (url, state))
            self.assertEqual(check.call_count, 1)
            self.assertEqual(mirrors.select(VERSION, state, PROVIDERS, NOW+mirrors.REVERIFY_SECONDS)[1]["verifiedAt"], NOW+mirrors.REVERIFY_SECONDS)
            self.assertEqual(check.call_count, 2)

    def test_fallback_and_bad_hash(self):
        old = {"host": PROVIDERS[0], "samples": ["a","b"], "verifiedAt": NOW}
        def probe(url, size, expected=None):
            if PROVIDERS[0] in url:
                raise OSError("offline")
            return 0.1 if PROVIDERS[1] in url else 0.2
        def verify(url, version):
            if PROVIDERS[1] in url:
                raise ValueError("bad hash")
            return ["a","b"]
        with patch.object(mirrors, "probe", side_effect=probe), patch.object(mirrors, "verify", side_effect=verify):
            url, state = mirrors.select(VERSION, old, PROVIDERS, NOW+1800)
            self.assertEqual(state["host"], PROVIDERS[2])
            self.assertTrue(url.startswith("https://"+PROVIDERS[2]+"/"))
        with patch.object(mirrors, "probe", side_effect=OSError("offline")):
            self.assertEqual(mirrors.select(VERSION, old, PROVIDERS, NOW+1800), (VERSION["downloadURL"], None))

    def test_feeds_and_validation(self):
        direct = {"name":"SideFeed","identifier":"io.test.feed","apps":[{"downloadURL":VERSION["downloadURL"],"versions":[dict(VERSION)]}]}
        url = mirrors.mirror_url(PROVIDERS[0], VERSION["downloadURL"])
        with patch.object(mirrors,"select",return_value=(url,{"host":PROVIDERS[0]})):
            main, fallback, state = mirrors.build_sources(direct,{},PROVIDERS)
        self.assertEqual(main["identifier"],direct["identifier"])
        self.assertEqual(main["apps"][0]["downloadURL"],url)
        self.assertEqual(main["apps"][0]["versions"][0]["downloadURL"],url)
        self.assertEqual(fallback["identifier"],"io.test.feed.direct")
        self.assertEqual(fallback["apps"],direct["apps"])
        self.assertEqual(main["apps"][0]["versions"][0]["sha256"],VERSION["sha256"])
        self.assertEqual(len(state),1)
        for original in ("https://example.com/foo.ipa",VERSION["downloadURL"]+"?token=secret"):
            with self.assertRaises(ValueError):
                mirrors.mirror_url(PROVIDERS[0],original)

if __name__ == "__main__":
    unittest.main()
