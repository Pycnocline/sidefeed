"""Build an AltStore Classic source from public GitHub Releases."""
import argparse
import fnmatch
import hashlib
import json
import os
import plistlib
import re
import struct
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from permissions import inspect_permissions, combine_permissions

API = "https://api.github.com"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
PNG = b"\x89PNG\r\n\x1a\n"


def load(path, default=None):
    if not path.exists() and default is not None:
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")


def api(path):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "SideFeed",
               "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        if not token or exc.code not in (403, 404):
            raise
        headers.pop("Authorization", None)
        with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=60) as r:
            return json.load(r)


def select_release(releases, pattern, channel):
    matches = []
    for release in releases:
        if release.get("draft") or not release.get("published_at"):
            continue
        if channel == "stable" and release.get("prerelease"):
            continue
        if channel == "prerelease" and not release.get("prerelease"):
            continue
        assets = [a for a in release.get("assets", [])
                  if a.get("state") == "uploaded" and a["name"].lower().endswith(".ipa")
                  and fnmatch.fnmatchcase(a["name"], pattern)]
        if assets:
            matches.append((release, assets))
    if not matches:
        raise ValueError("No matching published IPA")
    release, assets = max(matches, key=lambda pair: (pair[0]["published_at"], pair[0]["id"]))
    if len(assets) != 1:
        raise ValueError("Ambiguous IPA pattern: " + ", ".join(a["name"] for a in assets))
    return release, assets[0]


def field(info, key):
    value = info.get(key)
    if not isinstance(value, (str, int)) or not str(value).strip():
        raise ValueError("Info.plist missing " + key)
    return str(value)


def find_icon(archive, prefix, info):
    names = set(info.get("CFBundleIconFiles", []))
    for key in ("CFBundleIcons", "CFBundleIcons~ipad"):
        primary = info.get(key, {}).get("CFBundlePrimaryIcon", {})
        names.update(primary.get("CFBundleIconFiles", []))
        if primary.get("CFBundleIconName"):
            names.add(primary["CFBundleIconName"])
    if info.get("CFBundleIconFile"):
        names.add(info["CFBundleIconFile"])
    names = {Path(n).stem for n in names if isinstance(n, str)}
    candidates = []
    for member in archive.infolist():
        rel = member.filename.removeprefix(prefix)
        if not member.filename.startswith(prefix) or "/" in rel or not rel.lower().endswith(".png"):
            continue
        stem = re.sub(r"(?:@[0-9]+x|~(?:iphone|ipad))+$", "", Path(rel).stem)
        if not (stem in names or stem.lower().startswith("appicon")):
            continue
        if member.file_size > 10_000_000:
            continue
        data = archive.read(member)
        # CgBI and asset catalogs use the upstream avatar fallback.
        if data[:8] != PNG or data[12:16] != b"IHDR" or len(data) < 33:
            continue
        width, height = struct.unpack(">II", data[16:24])
        if width and height and width == height:
            candidates.append((width, member.filename, data))
    return max(candidates, default=(0, "", None))[-1]


def inspect_ipa(path):
    with zipfile.ZipFile(path) as archive:
        roots = [n for n in archive.namelist() if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]
        if len(roots) != 1:
            raise ValueError("IPA must contain one top-level app Info.plist")
        info = plistlib.loads(archive.read(roots[0]))
        result = {
            "bundleIdentifier": field(info, "CFBundleIdentifier"),
            "version": field(info, "CFBundleShortVersionString"),
            "buildVersion": field(info, "CFBundleVersion"),
            "name": str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or info["CFBundleIdentifier"]),
        }
        if info.get("MinimumOSVersion"):
            result["minOSVersion"] = str(info["MinimumOSVersion"])
        result["_permissions"] = inspect_permissions(archive, roots[0])
        return result, find_icon(archive, roots[0].removesuffix("Info.plist"), info)


def download_ipa(asset):
    url = asset["browser_download_url"]
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "github.com":
        raise ValueError("Only public GitHub HTTPS release assets are supported")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "app.ipa"
        digest = hashlib.sha256()
        total = 0
        request = urllib.request.Request(url, headers={"User-Agent": "SideFeed"})
        with urllib.request.urlopen(request, timeout=120) as response, path.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > asset["size"]:
                    raise ValueError("Download exceeds declared asset size")
                digest.update(chunk)
                out.write(chunk)
        if total != asset["size"]:
            raise ValueError("IPA size differs from release metadata")
        sha = digest.hexdigest()
        expected = asset.get("digest")
        if expected and expected.startswith("sha256:") and expected != "sha256:" + sha:
            raise ValueError("IPA SHA-256 differs from upstream")
        info, icon = inspect_ipa(path)
        return info, icon, sha


def app_key(entry):
    repo = entry["repository"]
    if not REPO_RE.fullmatch(repo):
        raise ValueError("repository must be owner/repo")
    pattern = entry.get("asset", "*.ipa")
    channel = entry.get("channel", "stable")
    if channel not in ("stable", "prerelease", "all"):
        raise ValueError("channel must be stable, prerelease or all")
    return entry.get("id") or f"{repo.lower()}:{pattern}:{channel}"


def sync_entry(entry, old, source, limit, root):
    repo = entry["repository"]
    pattern = entry.get("asset", "*.ipa")
    channel = entry.get("channel", "stable")
    meta = api("/repos/" + repo)
    if meta.get("private"):
        raise ValueError("Private repositories cannot be published")
    releases = api("/repos/" + repo + "/releases?per_page=100")
    release, asset = select_release(releases, pattern, channel)
    identity = [asset["id"], asset["updated_at"], asset["size"], asset.get("digest")]
    if old and old.get("assetIdentity") == identity and all("_permissions" in v for v in old["versions"]):
        state = dict(old)
    else:
        info, icon, sha = download_ipa(asset)
        if old and old["bundleIdentifier"] != info["bundleIdentifier"]:
            raise ValueError("Upstream IPA bundle identifier changed")
        icon_name = old.get("icon") if old else None
        if icon:
            icon_name = hashlib.sha256(info["bundleIdentifier"].encode()).hexdigest()[:24] + ".png"
            path = root / "icons" / icon_name
            if not path.exists() or path.read_bytes() != icon:
                path.write_bytes(icon)
        version = {k: info[k] for k in ("version", "buildVersion", "minOSVersion", "_permissions") if k in info}
        version.update(date=release["published_at"], localizedDescription=release.get("body") or "",
                       downloadURL=asset["browser_download_url"], size=asset["size"], sha256=sha)
        previous = [v for v in old.get("versions", []) if "_permissions" in v] if old else []
        versions = [version] + [v for v in previous
                                 if (v["version"], v["buildVersion"]) != (version["version"], version["buildVersion"])]
        state = {"assetIdentity": identity, "bundleIdentifier": info["bundleIdentifier"],
                 "name": info["name"], "icon": icon_name, "versions": versions[:limit]}
    versions = [dict(v) for v in state["versions"]][:limit]
    versions[0].update(date=release["published_at"], localizedDescription=release.get("body") or "",
                       downloadURL=asset["browser_download_url"])
    state["versions"] = versions
    icon_url = entry.get("iconURL")
    if not icon_url:
        icon_url = urllib.parse.urljoin(source["baseURL"], "icons/" + state["icon"]) if state.get("icon") else meta["owner"]["avatar_url"]
    latest = versions[0]
    app = {
        "name": entry.get("name") or state["name"],
        "bundleIdentifier": state["bundleIdentifier"],
        "developerName": entry.get("developerName") or meta["owner"]["login"],
        "localizedDescription": entry.get("description") or meta.get("description") or meta["html_url"],
        "iconURL": icon_url,
        "website": meta["html_url"],
        "versions": [{k: v for k, v in version.items() if not k.startswith("_")} for version in versions],
        "appPermissions": combine_permissions(versions),
        "version": latest["version"], "versionDate": latest["date"],
        "versionDescription": latest["localizedDescription"],
        "downloadURL": latest["downloadURL"], "size": latest["size"],
    }
    for key in ("subtitle", "tintColor", "category", "screenshots"):
        if key in entry:
            app[key] = entry[key]
    state["app"] = app
    return state


def run(root):
    config = load(root / "config.json")
    source = config["source"]
    limit = config.get("historyLimit", 5)
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("historyLimit must be positive")
    entries = config["apps"]
    keys = [app_key(e) for e in entries]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate application configuration ID")
    previous = load(root / "state.json", {})
    (root / "icons").mkdir(exist_ok=True)
    states, apps, failures, bundles = {}, [], [], set()
    for key, entry in zip(keys, entries):
        old = previous.get(key)
        try:
            state = sync_entry(entry, old, source, limit, root)
            print(f"OK {entry['repository']}: {state['versions'][0]['version']}", flush=True)
        except Exception as exc:
            failures.append(f"{entry['repository']}: {exc}")
            print(f"WARNING {failures[-1]}", file=sys.stderr, flush=True)
            if not old:
                continue
            state = old
        app = state["app"]
        if app["bundleIdentifier"] in bundles:
            raise ValueError("Duplicate bundle identifier: " + app["bundleIdentifier"])
        bundles.add(app["bundleIdentifier"])
        states[key] = state
        apps.append(app)
    result = {k: v for k, v in source.items() if k != "baseURL"}
    result.update(apps=apps, news=[])
    if "mirrors" in config:
        from mirrors import build_sources
        result, direct, mirror_state = build_sources(result, load(root / "mirrors.json", {}), config["mirrors"])
        write_json(root / "direct.json", direct)
        write_json(root / "mirrors.json", mirror_state)
    write_json(root / "source.json", result)
    write_json(root / "state.json", states)
    active = {s.get("icon") for s in states.values()}
    for state in previous.values():
        name = state.get("icon")
        if name and name not in active and re.fullmatch(r"[0-9a-f]{24}\.png", name):
            (root / "icons" / name).unlink(missing_ok=True)
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--failures-file", type=Path)
    args = parser.parse_args()
    failures = run(args.root)
    if args.failures_file:
        args.failures_file.write_text("\n".join(failures), encoding="utf-8")
    elif failures:
        sys.exit(1)
