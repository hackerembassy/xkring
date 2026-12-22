import assert from "node:assert/strict";
import { appendFile, readFile } from "node:fs/promises";
import test from "node:test";
import { runInNewContext } from "node:vm";

const script = await readFile(new URL("./docs/hop.js", import.meta.url), "utf8");
const members = ["https://a.test/", "http://b.test:8080/visit?q=1", "https://c.test/"];

async function visit(referrer, { ring = members, random = 0, fetch = () => Response.json(ring) } = {}) {
  const redirects = [];
  await runInNewContext(script, {
    URL,
    document: { referrer },
    window: { location: { replace: url => redirects.push(url) } },
    Math: { floor: Math.floor, random: () => random },
    fetch,
  });
  return redirects;
}

async function checkMember(url, request = fetch) {
  let response;
  try {
    response = await request(url, { signal: AbortSignal.timeout(10_000) });
    await response.body?.cancel();
  } catch (error) {
    return `${url} failed with ${error.cause?.code ?? error.message}`;
  }
  if (response.ok) return;

  let reason = `HTTP ${response.status}`;
  if (response.headers.get("cf-mitigated") === "challenge") reason += " (Cloudflare challenge)";
  const ray = response.headers.get("cf-ray");
  if (ray) reason += ` (CF-Ray ${ray})`;
  return `${url} returned ${reason}`;
}

async function proposeRemovals(ring, request = fetch) {
  const reachable = [];
  const warnings = [];
  for (const url of ring) {
    const warning = await checkMember(url, request);
    if (warning) warnings.push(warning);
    else reachable.push(url);
  }
  return { warnings, proposal: warnings.length && reachable.length ? reachable : null };
}

test("live checks propose removing failed members only if a valid ring remains", async () => {
  const ok = () => new Response();
  const offline = () => Promise.reject(new Error("offline"));
  const { warnings, proposal } = await proposeRemovals(members, url =>
    url === members[1] ? new Response(null, { status: 403 }) : ok());
  assert.deepEqual(warnings, [`${members[1]} returned HTTP 403`]);
  assert.deepEqual(proposal, [members[0], members[2]]);
  assert.equal((await proposeRemovals(members, ok)).proposal, null);
  assert.equal((await proposeRemovals(members, offline)).proposal, null);
});

test("docs/ring.json is a valid ring", async t => {
  const ring = JSON.parse(await readFile(new URL("./docs/ring.json", import.meta.url), "utf8"));
  const redirects = await visit("", { ring });
  assert.equal(redirects.length, 1, "Expected a nonempty ring of unique HTTP(S) hosts without credentials");
  assert.equal(redirects[0], ring[0]);

  if (process.env.CHECK_LIVE !== "1") return;
  if (!process.env.GITHUB_OUTPUT) {
    for (const url of ring) {
      await t.test(`GET ${url}`, async () => {
        const warning = await checkMember(url);
        if (warning) assert.fail(warning);
      });
    }
    return;
  }

  const { warnings, proposal } = await proposeRemovals(ring);
  for (const warning of warnings) {
    const message = warning.replaceAll("%", "%25").replaceAll(/[\r\n]/g, " ");
    console.warn(`::warning file=docs/ring.json::${message}`);
  }
  if (proposal) await appendFile(process.env.GITHUB_OUTPUT, `proposal=${JSON.stringify(proposal)}\n`);
});

test("matches only the hostname, preserves the destination URL and wraps around", async () => {
  assert.deepEqual(await visit("http://A.test:1234/path?x=1"), [members[1]]);
  assert.deepEqual(await visit("https://b.test/"), [members[2]]);
  assert.deepEqual(await visit(members[2]), [members[0]]);
  assert.deepEqual(await visit(members[0], { ring: [members[0]] }), [members[0]]);
});

test("an empty referrer selects a member from equal intervals", async () => {
  for (const random of [0, 0.32, 1 / 3, 0.66, 2 / 3, 0.999]) {
    assert.deepEqual(await visit("", { random }), [members[Math.floor(random * 3)]]);
  }
});

test("unknown hosts, subdomains and malformed referrers stay on the index", async () => {
  for (const referrer of ["https://other.test/", "https://sub.a.test/", "invalid"]) {
    assert.deepEqual(await visit(referrer), []);
  }
});

test("any invalid member prevents navigation", async () => {
  for (const invalid of [
    "/relative", "https://", "ftp://d.test", "javascript:alert(1)", 42, ["https://d.test/"],
    "https://user@d.test/", "https://:pass@d.test/", "http://A.test:80/duplicate",
  ]) {
    assert.deepEqual(await visit("", { ring: [...members, invalid] }), [], String(invalid));
  }
  for (const ring of [null, {}, [], "https://a.test/"]) {
    assert.deepEqual(await visit("", { ring }), []);
  }
});

test("network errors, unsuccessful responses and malformed JSON leave the link available", async () => {
  for (const fetch of [
    () => Promise.reject(new Error("offline")),
    () => Response.json(members, { status: 503 }),
    () => new Response("invalid JSON"),
  ]) {
    assert.deepEqual(await visit("", { fetch }), []);
  }
});
