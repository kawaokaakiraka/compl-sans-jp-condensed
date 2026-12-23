#!/usr/bin/env python3
"""IBM Plex のリリースから TTF とライセンスを取得します。"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

PACKAGES = {
    "@ibm/plex-sans-jp": "3.0.0",
    "@ibm/plex-sans-condensed": "2.0.0",
    "@ibm/plex-sans-sc": "1.1.0",
}

RELEASE = "https://github.com/IBM/plex/releases/download/{tag}/{asset}"


def release_url(spec: str) -> str:
    """'@ibm/plex-sans-jp@3.0.0' -> リリース zip の URL。"""
    name, _, version = spec.rpartition("@")
    if not name or not version:
        sys.exit(f"エラー: パッケージは NAME@VERSION の形で: {spec!r}")
    tag = urllib.parse.quote(f"{name}@{version}", safe="/")
    asset = name.lstrip("@").replace("/", "-") + ".zip"
    return RELEASE.format(tag=tag, asset=asset)


class HttpRange(io.RawIOBase):
    """Range 要求で読む、シーク可能な読み取り専用ファイル。"""

    def __init__(self, url: str):
        self.url = url
        with self._get(0, 0) as head:
            ranged = head.status == 206 and head.headers.get("Content-Range")
            if not ranged:
                raise OSError("Range 要求に応じないサーバー")
            self.size = int(head.headers["Content-Range"].rsplit("/", 1)[-1])
        self.pos = 0

    def _get(self, start: int, end: int):
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{end}"})
        for attempt in range(4):
            try:
                return urllib.request.urlopen(req, timeout=60)
            except (urllib.error.URLError, TimeoutError):
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.size}[whence]
        self.pos = base + offset
        return self.pos

    def readinto(self, buf):
        if self.pos >= self.size:
            return 0
        end = min(self.pos + len(buf), self.size) - 1
        with self._get(self.pos, end) as r:
            data = r.read()
        buf[: len(data)] = data
        self.pos += len(data)
        return len(data)


def open_zip(url: str, workdir: str) -> zipfile.ZipFile:
    try:
        raw = HttpRange(url)
        print(f"  {raw.size / 1e6:.0f} MB の zip から必要な分だけ読みます")
        return zipfile.ZipFile(io.BufferedReader(raw, buffer_size=4 << 20))
    except OSError as e:
        print(f"  Range が使えないので丸ごと落とします（{e}）")
    path = os.path.join(workdir, "package.zip")
    with urllib.request.urlopen(url, timeout=600) as r, open(path, "wb") as f:
        shutil.copyfileobj(r, f)
    return zipfile.ZipFile(path)


def pick_ttf(names: list[str]) -> dict[str, str]:
    """ファイル名 -> zip 内のパス。"""
    best: dict[str, tuple[int, str]] = {}
    for n in names:
        if not n.lower().endswith(".ttf"):
            continue
        parts = n.lower().split("/")
        rank = 0 if "unhinted" in parts else 2 if "hinted" in parts else 1
        base = os.path.basename(n)
        if base not in best or rank < best[base][0]:
            best[base] = (rank, n)
    return {base: path for base, (_, path) in best.items()}


def fetch(spec: str, out_dir: str, workdir: str) -> int:
    url = release_url(spec)
    print(f"取得中: {spec}")
    z = open_zip(url, workdir)
    with z:
        return extract(z, spec, out_dir, url)


def extract(z, spec, out_dir, url):
    names = z.namelist()
    ttfs = pick_ttf(names)
    if not ttfs:
        print(f"  警告: {spec} に TTF がありません")
        return 0
    for base, path in sorted(ttfs.items()):
        if "\\" in base or ":" in base:
            raise ValueError("Invalid TTF filename")
        with z.open(path) as src, open(os.path.join(out_dir, base), "wb") as dst:
            shutil.copyfileobj(src, dst)
    tag = os.path.basename(urllib.parse.unquote(url))[: -len(".zip")]
    licenses = [n for n in names if n.count("/") <= 1
                and os.path.basename(n).lower() in ("license.txt", "ofl.txt", "license", "ofl", "license.md", "ofl.md")]
    for n in licenses:
        with z.open(n) as src, open(os.path.join(out_dir, f"{tag}-{os.path.basename(n)}"), "wb") as dst:
            shutil.copyfileobj(src, dst)
    print(f"  TTF {len(ttfs)} / ライセンス {len(licenses)}")
    if not licenses:
        print(f"  警告: {spec} のライセンスが見つかりません")
    return len(ttfs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="sources", help="TTF の置き場所")
    ap.add_argument(
        "--package", action="append", metavar="NAME@VERSION",
        help="取得するパッケージ。省略時は既定の 3 つ",
    )
    args = ap.parse_args(argv)

    specs = args.package or [f"{n}@{v}" for n, v in PACKAGES.items()]
    os.makedirs(args.out, exist_ok=True)

    total = 0
    with tempfile.TemporaryDirectory() as tmp:
        for spec in specs:
            total += fetch(spec, args.out, tmp)

    if total == 0:
        sys.exit("エラー: TTF が 1 つも取れませんでした。"
                 "リリースの構成が変わった可能性があります。")
    print(f"\n{total} 個の TTF を {args.out}/ に集めました")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
