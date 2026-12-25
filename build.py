import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from html import escape
from http.client import HTTPException
from pathlib import Path
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:162.0) Gecko/20100101 Firefox/162.0"


def validate(ring):
    if not isinstance(ring, list) or not ring:
        raise ValueError("ring.json must be a nonempty array")

    ids = set()
    hosts = set()
    for member in ring:
        if not isinstance(member, dict) or set(member) != {"id", "url"}:
            raise ValueError("Each member must have an id and a url")
        member_id, url = member["id"], member["url"]
        if not isinstance(member_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", member_id):
            raise ValueError(f"Invalid member ID: {member_id!r}")
        if member_id in ids:
            raise ValueError(f"Duplicate member ID: {member_id}")
        ids.add(member_id)

        if not isinstance(url, str) or re.search(r"[\s\x00-\x1f\x7f\\]", url):
            raise ValueError(f"Invalid URL for {member_id}")
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
            raise ValueError(f"Expected an HTTP(S) URL without credentials for {member_id}")
        parts.port  # urlsplit validates the port only when accessed.
        if parts.hostname in hosts:
            raise ValueError(f"Duplicate hostname: {parts.hostname}")
        hosts.add(parts.hostname)


def build(ring, output):
    validate(ring)
    template = Path(__file__).with_name("redirect.html").read_text(encoding="utf-8")
    for directory, step in ((output, 1), (output / "next", 1), (output / "prev", -1)):
        directory.mkdir(exist_ok=True)
        stale = set(directory.glob("*.html"))
        for index, member in enumerate(ring):
            url = ring[(index + step) % len(ring)]["url"]
            page = directory / f"{member['id']}.html"
            page.write_text(template.replace("{{url}}", escape(url)), encoding="utf-8")
            stale.discard(page)
        for page in stale:
            page.unlink()


def _check_once(url):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=10):
            return None
    except HTTPError as error:
        error.close()
        reason = f"HTTP {error.code}"
        if error.headers.get("cf-mitigated") == "challenge":
            reason += " (Cloudflare challenge)"
        if ray := error.headers.get("cf-ray"):
            reason += f" (CF-Ray {ray})"
        return f"{url} returned {reason}"
    except (OSError, HTTPException, ValueError) as error:
        return f"{url} failed with {error}"


def check_member(url):
    warning = _check_once(url)
    for delay in (1, 2):
        if not warning:
            break
        sleep(delay)
        warning = _check_once(url)
    return warning


def check_live(ring):
    output = os.getenv("GITHUB_OUTPUT")
    reachable = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        warnings = pool.map(check_member, (member["url"] for member in ring))
        for member, warning in zip(ring, warnings):
            if not warning:
                reachable.append(member)
            elif output:
                message = warning.replace("%", "%25").replace("\r", " ").replace("\n", " ")
                print(f"::warning file=ring.json::{message}")
            else:
                print(warning)

    if len(reachable) < len(ring):
        if not output:
            raise SystemExit(1)
        if reachable:
            with open(output, "a", encoding="utf-8") as file:
                print(f"proposal={json.dumps(reachable)}", file=file)


if __name__ == "__main__":
    ring = json.loads(Path("ring.json").read_text(encoding="utf-8"))
    build(ring, Path("www"))
    if os.getenv("CHECK_LIVE") == "1":
        check_live(ring)
