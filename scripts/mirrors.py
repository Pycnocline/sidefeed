"""Select independently verified public GitHub Release accelerators."""
import concurrent.futures
import copy
import hashlib
import re
import time
import urllib.parse
import urllib.request

PROVIDERS = ("gh-proxy.com", "ghfast.top", "ghproxy.net")
SAMPLE = 65536
REVERIFY_SECONDS = 7 * 86400
HEADERS = {"User-Agent": "SideFeed/1.0", "Accept-Encoding": "identity"}


def mirror_url(host, original):
    u = urllib.parse.urlsplit(original)
    if (host not in PROVIDERS or u.scheme != "https" or u.netloc != "github.com"
            or u.query or u.fragment or not re.fullmatch(r"/[^/]+/[^/]+/releases/download/[^/]+/[^/]+\.ipa", u.path, re.I)):
        raise ValueError("Expected a public, version-pinned GitHub IPA URL")
    return f"https://{host}/{original}"


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        before, after = map(urllib.parse.urlsplit, (req.full_url, newurl))
        if after.scheme != "https" or after.netloc != before.netloc:
            raise ValueError("Accelerator redirects outside its HTTPS host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, range_header=None):
    headers = dict(HEADERS)
    if range_header:
        headers["Range"] = range_header
    opener = urllib.request.build_opener(SameHostRedirect())
    return opener.open(urllib.request.Request(url, headers=headers), timeout=12)


def sample_range(url, start, end, size):
    with request(url, f"bytes={start}-{end}") as response:
        if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
            raise ValueError("Incorrect partial response")
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("Unexpected content encoding")
        data = response.read(end - start + 2)
        if len(data) != end - start + 1:
            raise ValueError("Partial response is truncated")
        return data


def probe(url, size, expected=None):
    """Verify both ends of the asset, including total size and ZIP magic."""
    n = min(SAMPLE, size)
    started = time.monotonic()
    head = sample_range(url, 0, n - 1, size)
    if not head.startswith(b"PK\x03\x04"):
        raise ValueError("Response is not an IPA archive")
    tail = sample_range(url, size - n, size - 1, size) if size > n else head
    samples = [hashlib.sha256(b).hexdigest() for b in (head, tail)]
    if expected is not None and samples != expected:
        raise ValueError("Partial response differs from verified IPA")
    return time.monotonic() - started


def verify(url, version):
    """Download once, stream SHA-256 and retain two fingerprints for cheap probes."""
    size, expected = version["size"], version["sha256"]
    digest = hashlib.sha256()
    head, tail, count = b"", b"", 0
    deadline = time.monotonic() + 120
    with request(url) as response:
        if response.status != 200 or response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("Incorrect full response")
        length = response.headers.get("Content-Length")
        if length is not None and int(length) != size:
            raise ValueError("Incorrect full response size")
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            if count > size or time.monotonic() > deadline:
                raise ValueError("Full verification exceeded size or time limit")
            digest.update(chunk)
            if len(head) < SAMPLE:
                head = (head + chunk)[:SAMPLE]
            tail = (tail + chunk)[-SAMPLE:]
    if count != size or digest.hexdigest() != expected:
        raise ValueError("Full IPA SHA-256 or size mismatch")
    return [hashlib.sha256(b).hexdigest() for b in (head, tail)]


def select(version, previous, providers, now):
    original = version["downloadURL"]
    expected = previous.get("samples") if previous else None
    host = previous.get("host") if previous else None
    if host in providers:
        url = mirror_url(host, original)
        try:
            probe(url, version["size"], expected)
            if expected and now - previous.get("verifiedAt", 0) < REVERIFY_SECONDS:
                return url, previous
            samples = verify(url, version)
            return url, {"host": host, "samples": samples, "verifiedAt": now}
        except Exception as exc:
            print(f"MIRROR {host} failed recheck: {exc}", flush=True)
    candidates = []
    for candidate in providers:
        if candidate == host:
            continue
        url = mirror_url(candidate, original)
        try:
            latency = probe(url, version["size"], expected)
            candidates.append((latency, candidate, url))
        except Exception as exc:
            print(f"MIRROR {candidate} unavailable: {exc}", flush=True)
    for _, candidate, url in sorted(candidates):
        try:
            samples = verify(url, version)
            return url, {"host": candidate, "samples": samples, "verifiedAt": now}
        except Exception as exc:
            print(f"MIRROR {candidate} failed full verification: {exc}", flush=True)
    return original, None


def build_sources(direct, cache, providers):
    """Keep primary source identity; direct feed is a separate explicit fallback."""
    if not isinstance(providers, list) or any(p not in PROVIDERS for p in providers) or len(set(providers)) != len(providers):
        raise ValueError("Invalid or duplicate accelerator host")
    primary = copy.deepcopy(direct)
    fallback = copy.deepcopy(direct)
    fallback["name"] += " 直连"
    fallback["identifier"] += ".direct"
    fallback["subtitle"] = "iOS IPA 聚合源 · GitHub 直连"
    fallback["description"] = "使用上游 GitHub Release 原始下载地址，不经过第三方加速服务。"
    primary["description"] = "每 30 分钟同步公开 GitHub IPA，优先使用通过完整校验的第三方加速服务；无可用服务时使用原始链接。"
    versions = [v for app in primary["apps"] for v in app["versions"]]
    now = int(time.time())
    fresh = {}

    def choose(v):
        original = v["downloadURL"]
        key = hashlib.sha256((original + "\n" + v["sha256"]).encode()).hexdigest()
        try:
            url, state = select(v, cache.get(key), providers, now)
        except Exception as exc:
            print(f"MIRROR selection failed: {exc}", flush=True)
            url, state = original, None
        return v, key, url, state

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        for v, key, url, state in executor.map(choose, versions):
            v["downloadURL"] = url
            if state:
                fresh[key] = state
            print(f"MIRROR {v['version']}: {urllib.parse.urlsplit(url).hostname}", flush=True)
    for app in primary["apps"]:
        app["downloadURL"] = app["versions"][0]["downloadURL"]
    return primary, fallback, fresh
