import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import call, patch
from urllib.error import HTTPError

from build import build, check_live, check_member


MEMBERS = [
    {"id": "first", "url": "https://a.test/"},
    {"id": "second", "url": "http://b.test:8080/visit?q=1&lang=en#here"},
    {"id": "third", "url": "https://c.test/"},
]


class BuildTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "www"

    def test_one_page_per_id_redirects_to_next_url_and_wraps(self):
        build(MEMBERS, self.output)
        expected = {
            "first.html": "http://b.test:8080/visit?q=1&amp;lang=en#here",
            "second.html": "https://c.test/",
            "third.html": "https://a.test/",
        }
        self.assertEqual({p.name for p in self.output.iterdir()}, {"next", "prev"})
        for name, url in expected.items():
            page = (self.output / "next" / name).read_text()
            self.assertIn(f'<meta http-equiv="refresh" content="0; url={url}">', page)
            self.assertIn(f'<a href="{url}">', page)
            self.assertNotIn("<script", page)

    def test_prev_wraps_from_first_to_last(self):
        build(MEMBERS, self.output)
        previous = self.output / "prev"
        self.assertIn('content="0; url=https://c.test/"', (previous / "first.html").read_text())
        self.assertIn('content="0; url=https://a.test/"', (previous / "second.html").read_text())

    def test_rebuild_with_one_member(self):
        build(MEMBERS, self.output)
        old = self.output / "old"
        old.mkdir()
        (old / "file.txt").touch()
        with self.assertRaises(ValueError):
            build([], self.output)
        self.assertTrue((old / "file.txt").exists())
        build(MEMBERS[:1], self.output)
        self.assertFalse(old.exists())
        pages = {self.output / route / "first.html" for route in ("next", "prev")}
        self.assertEqual(set(self.output.rglob("*.html")), pages)
        for page in pages:
            self.assertIn('content="0; url=https://a.test/"', page.read_text())

    def test_invalid_ring_writes_nothing(self):
        for ring in [None, {}, [], ["https://a.test/"], [{}]]:
            with self.subTest(ring=ring), self.assertRaises(ValueError):
                build(ring, self.output)
        for member_id in [None, 42, "", "../outside", "a/b", "first"]:
            with self.subTest(member_id=member_id), self.assertRaises(ValueError):
                build(MEMBERS + [{"id": member_id, "url": "https://d.test/"}], self.output)
        for url in [
            None, 42, "/relative", "https://", "ftp://d.test", "javascript:alert(1)",
            "https://user@d.test/", "https://:pass@d.test/", "http://A.test:80/duplicate",
            "https://bad host/", "https://d.test:bad/",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                build(MEMBERS + [{"id": "fourth", "url": url}], self.output)
        self.assertFalse(self.output.exists())

    @patch("build.sleep")
    @patch("build.urlopen")
    def test_live_check_uses_firefox_and_reports_failures(self, urlopen, sleep):
        url = MEMBERS[0]["url"]
        self.assertIsNone(check_member(url))
        urlopen.assert_called_once()
        sleep.assert_not_called()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, url)
        self.assertIn("Firefox/", request.get_header("User-agent"))
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 10)

        headers = {"cf-mitigated": "challenge", "cf-ray": "abc"}
        urlopen.side_effect = HTTPError(url, 403, "Forbidden", headers, io.BytesIO())
        self.assertEqual(check_member(url), f"{url} returned HTTP 403 (Cloudflare challenge) (CF-Ray abc)")
        self.assertEqual(sleep.call_args_list, [call(1), call(2)])
        urlopen.side_effect = TimeoutError("timed out")
        self.assertIn("timed out", check_member(url))

    @patch("build.sleep")
    @patch("build.urlopen")
    def test_live_check_stops_when_challenged_member_recovers(self, urlopen, sleep):
        url = MEMBERS[0]["url"]
        challenge = HTTPError(url, 403, "Forbidden", {"cf-mitigated": "challenge"}, io.BytesIO())
        urlopen.side_effect = [challenge, urlopen.return_value]
        self.assertIsNone(check_member(url))
        sleep.assert_called_once_with(1)

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch("build.check_member")
    def test_live_proposal_keeps_whole_entries_and_never_empties_ring(self, check, log):
        output = self.output.parent / "github_output"
        with patch.dict(os.environ, GITHUB_OUTPUT=str(output)):
            check.return_value = None
            check_live(MEMBERS)
            check.return_value = "offline"
            check_live(MEMBERS)
            self.assertFalse(output.exists())
            second_checked = Event()

            def check_url(url):
                if url == MEMBERS[0]["url"]:
                    self.assertTrue(second_checked.wait(timeout=5))
                if url == MEMBERS[1]["url"]:
                    second_checked.set()
                    return "offline"

            check.side_effect = check_url
            check_live(MEMBERS)
        self.assertEqual(log.getvalue().splitlines(), ["::warning file=ring.json::offline"] * 4)
        self.assertEqual(json.loads(output.read_text().removeprefix("proposal=")), MEMBERS[::2])
