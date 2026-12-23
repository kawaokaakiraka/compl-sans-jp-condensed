"""IBM Plex の版選択と配布用フォントの生成。"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from fetch_plex import PACKAGES, fetch

FAMILY = "Compl Sans JP Condensed"
PREFIX = "ComplSansJP-Condensed"
TAG = re.compile(r"v(0|[1-9][0-9]*)\.([0-9]{3})")
SEMVER = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
DIST = Path("dist")


def releases(repo):
    """GitHub Releases をページ単位で取得する。"""
    for page in range(1, 101):
        data = subprocess.check_output([
            "gh", "api", f"repos/{repo}/releases?per_page=100&page={page}"
        ])
        items = json.loads(data)
        yield from items
        if len(items) < 100:
            return
    raise RuntimeError("Release pagination limit reached")


def version(text):
    if not SEMVER.fullmatch(text):
        raise ValueError(f"Unexpected package version: {text}")
    return tuple(map(int, text.split(".")))


def select_sources(items):
    latest = {}
    for item in items:
        if item["draft"] or item["prerelease"]:
            continue
        package, _, number = item["tag_name"].rpartition("@")
        if package not in PACKAGES or not SEMVER.fullmatch(number):
            continue
        if package not in latest or version(number) > version(latest[package][0]):
            latest[package] = (number, item["assets"])
    result = {}
    for pkg, minimum in PACKAGES.items():
        if pkg not in latest or version(latest[pkg][0]) < version(minimum):
            raise ValueError(f"No supported stable release for {pkg}")
        number, assets = latest[pkg]
        filename = pkg[1:].replace("/", "-") + ".zip"
        if not any(a["name"] == filename and a["state"] == "uploaded" for a in assets):
            raise ValueError(f"Missing release asset: {filename} ({number})")
        result[pkg] = number
    return result


def next_tag(sources, previous):
    published = {}
    for item in previous:
        if item["draft"]:
            raise ValueError("Review or remove the pending draft before auto-release")
        match = TAG.fullmatch(item["tag_name"])
        if match and not item["prerelease"]:
            published[int(match[1]) * 1000 + int(match[2])] = item
    if not published:
        return "v1.000"
    current = max(published)
    body = published[current]["body"] or ""
    old = {}
    for pkg in PACKAGES:
        matches = re.findall(re.escape(pkg) + r"@([0-9]+\.[0-9]+\.[0-9]+)(?![0-9.-])", body)
        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous source version: {pkg}")
        old[pkg] = matches[0]
        if version(sources[pkg]) < version(old[pkg]):
            raise ValueError(f"Upstream version decreased: {pkg}")
    if old == sources:
        return None
    major, minor = divmod(current + 1, 1000)
    return f"v{major}.{minor:03d}"


def plan():
    event = os.environ["GITHUB_EVENT_NAME"]
    sources = select_sources(releases("IBM/plex"))
    print(sources)
    if event == "schedule":
        tag = next_tag(sources, releases(os.environ["GITHUB_REPOSITORY"]))
    elif event == "push":
        tag = os.environ["GITHUB_REF_NAME"]
    elif event == "workflow_dispatch":
        tag = os.getenv("DRAFT_TAG") or "v0.000"
    else:
        raise ValueError(event)
    if tag is None:
        print("No upstream changes")
        return
    if not TAG.fullmatch(tag):
        raise ValueError("Expected a tag such as v1.000")
    Path("_sources.json").write_text(json.dumps(sources), encoding="utf-8")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print(f"tag={tag}", file=out)


def collect(src, sources):
    from build_all import WEIGHTS, index_ttf, sources_for

    licenses = []
    for pkg, number in sources.items():
        version(number)
        if not fetch(f"{pkg}@{number}", str(src), str(src)):
            raise ValueError(f"Missing fonts for {pkg}")
        prefix = pkg[1:].replace("/", "-")
        files = [f for f in src.glob(prefix + "-*")
                 if f.suffix.lower() != ".ttf" and
                 "SIL OPEN FONT LICENSE VERSION 1.1" in f.read_text(
                     encoding="utf-8", errors="replace").upper()]
        if not files:
            raise ValueError(f"Missing OFL 1.1 for {pkg}")
        licenses.extend(files)
    index = index_ttf(str(src))
    for w in WEIGHTS:
        parts = sources_for(index, w, "IBMPlexSansJP", "IBMPlexSansCondensed")
        if not all(parts) or f"ibmplexsanssc-{w}.ttf".lower() not in index:
            raise ValueError(f"Incomplete font sources for {w}")
    return licenses


def validate(fonts, tag, url):
    from fontTools.ttLib import TTFont
    from build_all import WEIGHTS
    import verify_family

    paths = [fonts / f"{PREFIX}-{w}.ttf" for w in WEIGHTS]
    if set(fonts.glob("*.ttf")) != set(paths):
        raise ValueError("Expected eight font files")
    if verify_family.main([str(p) for p in paths]):
        raise ValueError("Family validation failed")
    for path, weight in zip(paths, (100, 200, 300, 400, 450, 500, 600, 700), strict=True):
        with TTFont(path) as font:
            name = font["name"].getDebugName
            if (name(5) != "Version " + tag[1:] or name(11) != url
                    or "IBM" not in (name(0) or "") or font["OS/2"].usWeightClass != weight):
                raise ValueError(f"Unexpected metadata in {path.name}")
            cmap = font.getBestCmap()
            if len(cmap) < 30000 or any(ord(c) not in cmap for c in "日本語あア龙A0ΩЯ"):
                raise ValueError(f"Missing characters in {path.name}")
            for ch in "日本語あア":
                advance = font["hmtx"][cmap[ord(ch)]][0]
                if advance != round(font["head"].unitsPerEm * 0.8):
                    raise ValueError(f"Unexpected advance in {path.name}: {ch}")
    return paths


def build():
    tag = os.environ["FONT_TAG"]
    sources = json.loads(Path("_sources.json").read_text(encoding="utf-8"))
    if not TAG.fullmatch(tag) or set(sources) != set(PACKAGES):
        raise ValueError("Invalid build plan")
    url = os.environ["GITHUB_SERVER_URL"] + "/" + os.environ["GITHUB_REPOSITORY"]
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as root:
        src, fonts = Path(root) / "sources", Path(root) / "fonts"
        src.mkdir()
        licenses = collect(src, sources)
        subprocess.run([sys.executable, "build_all.py", "--src", str(src), "--out", str(fonts),
                        "--family", FAMILY, "--prefix", PREFIX, "--font-version", tag[1:],
                        "--vendor-url", url], check=True)
        files = validate(fonts, tag, url)
        specs = [f"{k}@{v}" for k, v in sources.items()]
        with ZipFile(DIST / f"{PREFIX}-{tag}.zip", "w", ZIP_DEFLATED) as z:
            for path in files + licenses:
                folder = "fonts" if path in files else "licenses"
                z.write(path, folder + "/" + path.name)
            for doc in ("NOTICE", "OFL.txt", "LICENSE-CODE"):
                z.write(doc)
            z.writestr("sources.json", json.dumps(sources, indent=2) + "\n")
        notes = "全8ウェイトの TTF は ComplSansJP-Condensed で始まる ZIP に収録しています。\n\n"
        notes += "使用した IBM Plex のリリース\n\n" + "".join(f"- `{s}`\n" for s in specs)
        (DIST / "notes.md").write_text(notes, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "build"])
    args = parser.parse_args()
    {"plan": plan, "build": build}[args.command]()
