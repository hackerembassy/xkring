# xkring

Each hackerspace links to `prev/<id>.html` and `next/<id>.html` using its own ID.
A zero-second HTML meta refresh sends visitors to the previous or next site in
[ring.json](ring.json), wrapping in both directions.
No JavaScript or referrer is needed.
Visitors who block automatic redirects can follow the link on the page.

## Join the ring

1. Add an entry to `ring.json` in a pull request, for example
   `{"id": "epops", "url": "https://epops.space/"}`.
   The workflow adds status fields on failure.
   Choose a unique, stable ID starting with a lowercase letter or digit.
   Use only lowercase ASCII letters, digits, hyphens and underscores.
   Use one absolute HTTP or HTTPS URL per hostname and omit credentials.
2. Run the checks below. Keep the list nonempty and make sure your URL is reachable.
3. Once published, put these links on your site, replacing `epops` with **your own ID**.
   Replace any old `<id>.html` link with `next/<id>.html`.
   Until the [homepage](https://github.com/hackerembassy/xkring/issues/4) is live,
   omit the middle `xkring` link and ignore the warning about it.

```html
<a href="https://hackerembassy.github.io/xkring/prev/epops.html"
   style="display: inline-block; border: 1px solid; padding: 4px 8px;">
  ← Previous
</a>
<a href="https://hackerembassy.github.io/xkring/"
   style="display: inline-block; border: 1px solid; padding: 4px 8px;">
  xkring
</a>
<a href="https://hackerembassy.github.io/xkring/next/epops.html"
   style="display: inline-block; border: 1px solid; padding: 4px 8px;">
  Next →
</a>
```

For example, if `epops` is last and `hackem` is first, `next/epops.html` redirects
to `https://hackem.cc/`. Reordering the ring requires no changes to member links.

The live check looks for all three `<a href>` links in your HTML and warns about
missing ones. It accepts `next/<id>` and `prev/<id>` with or without `.html`.
It ignores comments and plain text and doesn't run JavaScript.

## Member status

Members are online by default. Online members must omit `meta`. Offline members
must have both `meta.reason` and `meta.since`. The first failed check after retries
records the reason and the UTC time of the failure in `ring.json`.

```json
{"id": "epops", "url": "https://epops.space/", "online": false, "meta": {"reason": "offline 502", "since": "2026-12-24T04:17:00Z"}}
```

| Result | `online` | `reason` |
|---|---|---|
| 2xx on recovery | removed | removed |
| 401, 403, 429 or a Cloudflare challenge | unchanged | unchanged |
| Any other HTTP error | `false` | `offline 502` |
| No response | `false` | `offline <error>` |

Further failures leave `meta.since` and the original reason unchanged. The first
2xx response after an outage removes both `online` and `meta`. Further successful checks
make no changes. If every member is offline, no status changes.
Offline members currently stay in the ring, and missing links only cause warnings.

## Test locally

Run from the repository root with Python 3.11+. No packages are required.

```sh
python3 -m unittest
python3 build.py
CHECK_LIVE=1 python3 build.py
```

The build validates `ring.json`, then deletes and recreates `www/`. It writes
redirects to `www/prev/` and `www/next/` using
[redirect.html](redirect.html). The directory is generated and ignored by Git.
The last command checks up to 16 members in parallel using GET requests with a
Firefox user agent and a 10-second network timeout per attempt. It follows
redirects and retries failed checks, including Cloudflare challenges, after
1 second and then 2 seconds. Locally, the command leaves `ring.json` unchanged and
fails if any site is offline after three attempts.

To try the page, run `python3 -m http.server 8000 --bind 127.0.0.1 --directory www`
and open `http://127.0.0.1:8000/next/epops.html` with JavaScript disabled.

## Publish with GitHub Pages

In **Settings → Pages → Build and deployment**, select **GitHub Actions** as the
[publishing source](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).
If `main` is protected, allow GitHub Actions to push to it.

The [workflow](.github/workflows/pages.yml) checks pull requests, pushes to
`main` and, once a day, the current `main`. Invalid rings and build or test failures block publication. Live check
failures produce warnings because a site can block GitHub runners.

On `main`, Pages publishes only the generated HTML in `www/`. A separate job commits
status changes only on failure or recovery, unless `main` has changed since the
run started.
