# xkring

Each hackerspace links to [xkring](https://hackerembassy.github.io/xkring/).
Clicking the link takes visitors to the next site in [ring.json](docs/ring.json).
The last site links back to the first. Back returns visitors to the site they came from.

## Join the ring

1. Add your site's absolute HTTP or HTTPS URL to `docs/ring.json` in a pull request.
   Its position sets the order. Use one entry per hostname and omit credentials.
   Subdomains count as separate hosts. Matching ignores the scheme, port, path and query.
2. Run the checks below. Keep the list nonempty and make sure your URL is reachable.
3. Once your entry is published, put this link on the listed hostname.

```html
<a href="https://hackerembassy.github.io/xkring/"
   referrerpolicy="origin"
   style="display: inline-block; border: 1px solid; padding: 4px 8px;">
  Next hackerspace →
</a>
```

The link shares the origin without the page path or query. A direct visit or a
[referrer policy](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Referrer-Policy)
that hides the referrer sends visitors to a random member, with equal odds for each.
An unknown hostname, disabled JavaScript or a missing or invalid ring leaves the
GitHub link on screen.

## Test locally

Use Node.js 24. No install or build step is needed.

```sh
node --test
CHECK_LIVE=1 node --test
```

To try the page, run `python3 -m http.server 8000 --bind 127.0.0.1 --directory docs`
and open `http://127.0.0.1:8000/` directly in Firefox. This visits a random member.
Disable JavaScript and reopen the URL to see the fallback link.

## Publish with GitHub Pages

In **Settings → Pages → Build and deployment**, select **GitHub Actions** as the
[publishing source](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).
The [workflow](.github/workflows/pages.yml) runs both checks on pull requests and
pushes to `main`. Each member must return a 2xx response to a GET within 10 seconds
after following redirects.

Only a successful push to `main` publishes `docs/`. A temporary member outage
blocks a new deployment and leaves the previous version online.
