# xkring

Each hackerspace links to `prev/<id>.html` and `next/<id>.html` using its own ID.
A zero-second HTML meta refresh sends visitors to the previous or next site in
[ring.json](ring.json), wrapping in both directions. Existing `<id>.html` links
still go forward. No JavaScript or referrer is needed.
Visitors who block automatic redirects can follow the link on the page.

## Join the ring

1. Add an entry to `ring.json` in a pull request, for example
   `{"id": "epops", "url": "https://epops.space/"}`.
   Choose a unique, stable ID starting with a lowercase letter or digit.
   Use only lowercase ASCII letters, digits, hyphens and underscores.
   Use one absolute HTTP or HTTPS URL per hostname and omit credentials.
2. Run the checks below. Keep the list nonempty and make sure your URL is reachable.
3. Once published, put these links on your site, replacing `epops` with **your own ID**.
   If you already link to `/xkring/`, replace that link too.

```html
<a href="https://hackerembassy.github.io/xkring/prev/epops.html"
   style="display: inline-block; border: 1px solid; padding: 4px 8px;">
  ← Previous
</a>
<a href="https://hackerembassy.github.io/xkring/next/epops.html"
   style="display: inline-block; border: 1px solid; padding: 4px 8px;">
  Next →
</a>
```

For example, if `epops` is last and `hackem` is first, `next/epops.html` redirects
to `https://hackem.cc/`. Reordering the ring requires no changes to member links.

## Test locally

Run from the repository root with Python 3. No packages are required.

```sh
python3 -m unittest
python3 build.py
CHECK_LIVE=1 python3 build.py
```

The build validates `ring.json` and writes each redirect to `www/prev/`, `www/next/` and `www/` using
[redirect.html](redirect.html). The directory is generated and ignored by Git.
The last command checks up to 16 members in parallel using GET requests with a
Firefox user agent and a 10-second network timeout per attempt. It follows
redirects and retries failed checks, including Cloudflare challenges, after
1 second and then 2 seconds. The command fails locally if any site fails to
return a 2xx response in three attempts.

To try the page, run `python3 -m http.server 8000 --bind 127.0.0.1 --directory www`
and open `http://127.0.0.1:8000/next/epops.html` with JavaScript disabled.

## Publish with GitHub Pages

In **Settings → Pages → Build and deployment**, select **GitHub Actions** as the
[publishing source](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).
In **Settings → Actions → General → Workflow permissions**, enable
**Allow GitHub Actions to create and approve pull requests**.

The [workflow](.github/workflows/pages.yml) checks pull requests and pushes to
`main`. Invalid rings and build or test failures block publication. Live check
failures produce warnings because a site can block GitHub runners.

On pushes to `main`, Pages publishes only the generated HTML in `www/`. A separate
job opens or updates one pull request to remove members that failed the live
check. Review each URL before merging. If every member fails, the workflow
leaves the ring intact and skips proposing an empty list.
