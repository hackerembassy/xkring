async function hop() {
  const response = await fetch("./ring.json");
  if (!response.ok) return;

  const ring = await response.json();
  if (!Array.isArray(ring) || !ring.length) return;

  const hosts = new Map();
  for (const [index, member] of ring.entries()) {
    if (typeof member !== "string" || !/^https?:\/\//i.test(member)) return;
    const url = new URL(member);
    if (url.username || url.password || hosts.has(url.hostname)) return;
    hosts.set(url.hostname, index);
  }

  if (!document.referrer) {
    window.location.replace(ring[Math.floor(Math.random() * ring.length)]);
    return;
  }

  const index = hosts.get(new URL(document.referrer).hostname);
  if (index !== undefined) {
    window.location.replace(ring[(index + 1) % ring.length]);
  }
}

hop().catch(console.error);
