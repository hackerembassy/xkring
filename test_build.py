import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError, URLError

from build import (
    LINK_ROOT,
    build,
    check_live,
    check_member,
    main,
    missing_links,
    validate,
)

MEMBERS = [
    {"id": "first", "url": "https://a.test/"},
    {"id": "second", "url": "http://b.test:8080/visit?q=1&lang=en#here"},
    {"id": "third", "url": "https://c.test/"},
]


class Response(io.BytesIO):
    status = 200


def http_error(code, headers=None):
    return HTTPError("https://a.test/", code, "Error", headers or {}, io.BytesIO())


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
        self.assertIn(
            'content="0; url=https://c.test/"', (previous / "first.html").read_text()
        )
        self.assertIn(
            'content="0; url=https://a.test/"', (previous / "second.html").read_text()
        )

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
        for ring in [[], [{}], [{"id": "first"}], [{"url": "https://a.test/"}]]:
            with self.subTest(ring=ring), self.assertRaises(ValueError):
                build(ring, self.output)
        with self.assertRaisesRegex(ValueError, "Duplicate member ID"):
            build(MEMBERS + [{"id": "first", "url": "https://d.test/"}], self.output)
        self.assertFalse(self.output.exists())

    def test_invalid_id_preserves_existing_output(self):
        self.output.mkdir()
        old = self.output / "old.html"
        old.touch()
        for member_id in [None, 42, [], "", "../outside", "a/b", r"a\b", "a.b", "a\n"]:
            with self.subTest(member_id=member_id), self.assertRaises(ValueError):
                build([{**MEMBERS[0], "id": member_id}], self.output)
        self.assertEqual(list(self.output.iterdir()), [old])

    def test_inconsistent_member_status_writes_nothing(self):
        for status in [
            {"online": False},
            {"online": False, "meta": None},
            {"online": False, "meta": {"reason": "offline 502"}},
            {"online": False, "meta": {"since": "2026-01-01T00:00:00Z"}},
            {"online": True, "meta": {"reason": "200"}},
            {"meta": {"reason": "offline 502", "since": "2026-01-01T00:00:00Z"}},
        ]:
            with (
                self.subTest(status=status),
                self.assertRaisesRegex(ValueError, "second"),
            ):
                build([MEMBERS[0], {**MEMBERS[1], **status}], self.output)
        self.assertFalse(self.output.exists())

    def test_offline_members_stay_in_the_ring(self):
        meta = {"reason": "offline 502", "since": "2026-01-01T00:00:00Z"}
        offline = {**MEMBERS[1], "online": False, "meta": meta}
        build([MEMBERS[0], offline, MEMBERS[2]], self.output)
        for page in ("next/first.html", "prev/third.html"):
            self.assertIn("http://b.test:8080/", (self.output / page).read_text())
        self.assertTrue((self.output / "next/second.html").exists())

    def test_missing_links(self):
        root = LINK_ROOT
        following, previous = f"{root}next/first", f"{root}prev/first"
        everything = [following, previous, root]
        for html, missing in [
            ("", everything),
            (f'<a href="https://{following}.html">', [previous, root]),
            (f'<a href="https://{following}">', [previous, root]),
            (f'<a href="https://{previous}.html">', [following, root]),
            (f'<a href="https://{root}">', [following, previous]),
            (f'<a href="https://{root}first.html">', everything),
            (f'<a href="https://{following}-other.html">', everything),
            (f'<a href="https://{root}.html">', everything),
            (f'<a href="https://other.test/" href="https://{following}">', everything),
            (f'<A HREF="//{following}.html?q=1#x">', [previous, root]),
            ('<a href="https://[">', everything),
            (" ".join(f"https://{link}" for link in everything), everything),
            (f'<!-- <a href="https://{following}">Next</a> -->', everything),
            (f'<script>`<a href="https://{previous}">`</script>', everything),
            (f'<link href="https://{previous}">', everything),
            (f'<a data-href="https://{following}">', everything),
            (f'<a href="https://other.test/?to=https://{previous}">', everything),
            (" ".join(f'<a href="https://{link}">Go</a>' for link in everything), []),
        ]:
            with self.subTest(html=html):
                self.assertEqual(missing_links(html, "first"), missing)

    @patch("build.sleep")
    @patch("build.urlopen")
    def test_long_decimal_references_keep_links_and_status(self, urlopen, sleep):
        links = "".join(
            f'<a href="https://{LINK_ROOT}{path}">Go</a>'
            for path in ("", "next/first.html", "prev/first.html")
        )
        zeros = "0" * 4300
        for location, html in [
            ("text", "<p>&#" + "9" * 4500 + ";</p>" + links),
            ("alt", f'<img alt="&#{zeros}65;">' + links),
            ("href", links.replace("first", f"&#{zeros}102;irst")),
        ]:
            with self.subTest(location=location):
                urlopen.reset_mock()
                urlopen.return_value = Response(html.encode())
                self.assertEqual(check_member(MEMBERS[0]), ("online", "200", []))
                urlopen.assert_called_once()
                sleep.assert_not_called()

    @patch("build.sleep")
    @patch("build.urlopen")
    def test_check_classifies_responses(self, urlopen, sleep):
        member = MEMBERS[0]
        urlopen.return_value = Response()
        state, reason, missing = check_member(member)
        self.assertEqual((state, reason, len(missing)), ("online", "200", 3))
        urlopen.assert_called_once()
        sleep.assert_not_called()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, member["url"])
        self.assertIn("Firefox/", request.get_header("User-agent"))
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 10)

        challenge = {"cf-mitigated": "challenge", "cf-ray": "abc"}
        for error, expected in [
            (http_error(401), ("blocked", "blocked 401", [])),
            (
                http_error(403, challenge),
                ("blocked", "blocked 403 (Cloudflare challenge, CF-Ray abc)", []),
            ),
            (http_error(429), ("blocked", "blocked 429", [])),
            (
                http_error(503, challenge),
                ("blocked", "blocked 503 (Cloudflare challenge, CF-Ray abc)", []),
            ),
            (http_error(404), ("offline", "offline 404", [])),
            (
                http_error(522, {"cf-ray": "abc"}),
                ("offline", "offline 522 (CF-Ray abc)", []),
            ),
            (
                URLError(OSError("no such host")),
                ("offline", "offline no such host", []),
            ),
            (TimeoutError("timed out"), ("offline", "offline timed out", [])),
            (TimeoutError(), ("offline", "offline TimeoutError", [])),
        ]:
            with self.subTest(expected=expected):
                sleep.reset_mock()
                urlopen.side_effect = error
                self.assertEqual(check_member(member), expected)
                self.assertEqual(sleep.call_args_list, [call(1), call(2)])

    @patch("build.sleep")
    @patch("build.urlopen")
    def test_check_stops_when_challenged_member_recovers(self, urlopen, sleep):
        urlopen.side_effect = [
            http_error(403, {"cf-mitigated": "challenge"}),
            Response(),
        ]
        self.assertEqual(check_member(MEMBERS[0])[0], "online")
        sleep.assert_called_once_with(1)

    @patch("build.urlopen")
    def test_unfinished_response_is_online_and_its_html_is_used(self, urlopen):
        response = Response()
        html = f'<a href="https://{LINK_ROOT}next/first.html">'.encode()
        response.read1 = Mock(side_effect=[html, TimeoutError("timed out")])
        urlopen.return_value = response
        state, _, missing = check_member(MEMBERS[0])
        self.assertEqual((state, len(missing)), ("online", 2))

        response = Response()
        response.read1 = Mock(return_value=b"x" * 65536)
        urlopen.return_value = response
        self.assertEqual(check_member(MEMBERS[0])[0], "online")
        self.assertLess(response.read1.call_count, 20)

    @patch("build.datetime")
    @patch("sys.stdout", new_callable=io.StringIO)
    @patch("build.check_member")
    def test_statuses_and_since(self, check, log, clock):
        first = "2026-01-01T00:00:00Z"
        later = "2026-01-02T00:00:00Z"
        clock.now.return_value.strftime.return_value = first
        results = {
            "first": ("offline", "offline 502", []),
            "second": ("online", "200", []),
        }
        check.side_effect = lambda member: results[member["id"]]
        ring, offline = check_live(MEMBERS[:2])
        self.assertTrue(offline)
        self.assertFalse(ring[0]["online"])
        self.assertEqual(ring[0]["meta"], {"reason": "offline 502", "since": first})
        self.assertEqual(ring[1], MEMBERS[1])

        clock.now.return_value.strftime.return_value = later
        results["first"] = ("offline", "offline 503", [])
        self.assertEqual(check_live(ring), (ring, True))
        results["first"] = ("blocked", "blocked 403", [])
        self.assertEqual(check_live(ring), (ring, False))
        self.assertEqual(check_live(MEMBERS[:2]), (MEMBERS[:2], False))

        results["first"] = ("online", "200", [])
        recovered, offline = check_live(ring)
        self.assertFalse(offline)
        self.assertEqual(recovered, MEMBERS[:2])
        self.assertFalse(ring[0]["online"])
        self.assertEqual(check_live(recovered), (recovered, False))

        results["first"] = ("offline", "offline 502", [])
        ring, _ = check_live(recovered)
        self.assertEqual(ring[0]["meta"]["since"], later)

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch("build.check_member", return_value=("offline", "offline 502", []))
    def test_statuses_are_unchanged_when_everyone_is_offline(self, check, log):
        self.assertEqual(check_live(MEMBERS), (MEMBERS, True))
        self.assertIn("Every member is offline", log.getvalue())

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch("build.check_member")
    def test_main_outputs_the_ring_in_actions_and_fails_locally(self, check, log):
        results = {
            "first": ("online", "200", ["some link"]),
            "second": ("offline", "offline 100%", []),
            "third": ("blocked", "blocked 403", []),
        }
        directory = self.output.parent
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory)
        source = json.dumps(MEMBERS)
        Path("ring.json").write_text(source)
        with patch.dict(os.environ, CHECK_LIVE="1", GITHUB_OUTPUT="github_output"):
            check.return_value = ("online", "200", [])
            main()
            self.assertFalse(Path("github_output").exists())
            check.side_effect = lambda member: results[member["id"]]
            main()
        self.assertEqual(
            log.getvalue().splitlines(),
            [
                "::warning file=ring.json::https://a.test/ has no link to some link",
                f"::warning file=ring.json::{MEMBERS[1]['url']} offline 100%25",
                "::warning file=ring.json::https://c.test/ blocked 403",
            ],
        )
        lines = Path("github_output").read_text().splitlines()
        self.assertEqual(
            (lines[0], lines[-1], len(lines)), ("ring<<END_RING", "END_RING", 7)
        )
        ring = json.loads("\n".join(lines[1:-1]))
        validate(ring)
        self.assertEqual(ring[0], MEMBERS[0])
        self.assertFalse(ring[1]["online"])
        self.assertEqual(ring[2], MEMBERS[2])

        with patch.dict(os.environ, CHECK_LIVE="1"):
            os.environ.pop("GITHUB_OUTPUT", None)
            with self.assertRaises(SystemExit):
                main()
        self.assertEqual(Path("ring.json").read_text(), source)
        self.assertTrue((directory / "www/next/first.html").exists())
