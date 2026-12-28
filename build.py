import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from html import escape
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:162.0) Gecko/20100101 Firefox/162.0"
LINK_ROOT = "hackerembassy.github.io/xkring/"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def validate(ring):
    if not ring or not all({"id", "url"} <= set(member) for member in ring):
        raise ValueError("ring.json must list members with an id and a url")
    ids = set()
    for member in ring:
        member_id = member["id"]
        if not isinstance(member_id, str) or not re.fullmatch(r"[\w-]+", member_id):
            raise ValueError(f"Invalid member ID: {member_id!r}")
        if member_id in ids:
            raise ValueError("Duplicate member ID")
        ids.add(member_id)
        if not member.get("online", True):
            meta = member.get("meta")
            if (
                not isinstance(meta, dict)
                or not meta.get("reason")
                or not meta.get("since")
            ):
                raise ValueError(
                    f"Offline member {member['id']} requires meta.reason and meta.since"
                )
        elif "meta" in member:
            raise ValueError(f"Online member {member['id']} must not have meta")


def build(ring, output):
    validate(ring)
    template = Path(__file__).with_name("redirect.html").read_text(encoding="utf-8")
    if output.exists():
        shutil.rmtree(output)
    for directory, step in ((output / "next", 1), (output / "prev", -1)):
        directory.mkdir(parents=True)
        for index, member in enumerate(ring):
            target = ring[(index + step) % len(ring)]
            # TODO(#6): skip offline members
            # others = (ring[(index + step * n) % len(ring)] for n in range(1, len(ring)))
            # target = next((other for other in others if other.get("online", True)), member)
            page = directory / f"{member['id']}.html"
            page.write_text(
                template.replace("{{url}}", escape(target["url"])), encoding="utf-8"
            )


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = next((value for name, value in attrs if name == "href"), None)
        if not href:
            return
        try:
            url = urlsplit(href.strip())
        except ValueError:
            return
        if url.scheme in ("", "http", "https") and url.netloc:
            self.links.add(url.netloc.lower() + url.path)


def normalize_charrefs(html):
    """Keep long decimal references within HTMLParser's integer conversion limit."""
    parts = html.split("&#")
    for i in range(1, len(parts)):
        part = parts[i]
        rest = part.lstrip("0123456789")
        size = len(part) - len(rest)
        if size > 7:
            # Unicode code points have at most seven decimal digits.
            digits = part[:size].lstrip("0") or "0"
            parts[i] = (digits if len(digits) <= 7 else "65533") + rest
    return "&#".join(parts)


def missing_links(html, member_id):
    parser = _LinkParser()
    parser.feed(normalize_charrefs(html))
    parser.close()
    links = [f"{LINK_ROOT}next/{member_id}", f"{LINK_ROOT}prev/{member_id}"]
    missing = [
        link
        for link in links
        if link not in parser.links and f"{link}.html" not in parser.links
    ]
    if LINK_ROOT not in parser.links:
        missing.append(LINK_ROOT)
    return missing


def _read_html(response):
    # Some live sites never close the response, so stop at 1 MB or about 10 seconds.
    body = b""
    deadline = monotonic() + 10
    try:
        while len(body) < 1_000_000 and monotonic() < deadline:
            chunk = response.read1(65536)
            if not chunk:
                break
            body += chunk
    except (OSError, HTTPException, ValueError):
        pass  # The site already returned a 2xx status.
    return body.decode("utf-8", "replace")


def _check_once(member):
    """Return the state (online, blocked or offline), its reason and missing links."""
    request = Request(member["url"], headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=10) as response:
            missing = missing_links(_read_html(response), member["id"])
            # TODO(#7): disable members without all webring links
            # if missing:
            #     return "offline", "no webring", missing
            return "online", str(response.status), missing
    except HTTPError as error:
        error.close()
        challenge = error.headers.get("cf-mitigated") == "challenge"
        details = ["Cloudflare challenge"] if challenge else []
        if ray := error.headers.get("cf-ray"):
            details.append(f"CF-Ray {ray}")
        state = "blocked" if challenge or error.code in (401, 403, 429) else "offline"
        reason = f"{state} {error.code}" + (
            f" ({', '.join(details)})" if details else ""
        )
        return state, reason, []
    except (OSError, HTTPException, ValueError) as error:
        cause = getattr(error, "reason", None) or error
        return "offline", f"offline {str(cause) or type(cause).__name__}", []


def check_member(member):
    result = _check_once(member)
    for delay in (1, 2):
        if result[0] == "online":
            break
        sleep(delay)
        result = _check_once(member)
    return result


def _warn(message):
    if os.getenv("GITHUB_OUTPUT"):
        message = message.replace("%", "%25").replace("\r", " ").replace("\n", " ")
        message = f"::warning file=ring.json::{message}"
    print(message)


def check_live(ring):
    """Return the ring with updated statuses and whether any member is offline."""
    now = datetime.now(UTC).strftime(TIME_FORMAT)
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(check_member, ring))

    updated = []
    for member, (state, reason, missing) in zip(ring, results):
        if state != "online":
            _warn(f"{member['url']} {reason}")
        if missing:
            _warn(f"{member['url']} has no link to {', '.join(missing)}")
        was_online = member.get("online", True)
        if state == "offline" and was_online:
            member = {
                **member,
                "online": False,
                "meta": {"reason": reason, "since": now},
            }
        elif state == "online" and not was_online:
            member = {k: v for k, v in member.items() if k not in ("online", "meta")}
        updated.append(member)

    states = {state for state, _, _ in results}
    if states == {"offline"}:
        _warn("Every member is offline, so statuses were left unchanged")
        return ring, True
    return updated, "offline" in states


def format_ring(ring):
    members = ",\n".join(
        f"  {json.dumps(member, ensure_ascii=False)}" for member in ring
    )
    return f"[\n{members}\n]"


def main():
    ring = json.loads(Path("ring.json").read_text(encoding="utf-8"))
    build(ring, Path("www"))
    output = os.getenv("GITHUB_OUTPUT")
    if os.getenv("CHECK_LIVE") == "1":
        updated, offline = check_live(ring)
        if output and updated != ring:
            with open(output, "a", encoding="utf-8") as file:
                print(f"ring<<END_RING\n{format_ring(updated)}\nEND_RING", file=file)
        if offline and not output:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
