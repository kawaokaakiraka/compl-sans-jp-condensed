#!/usr/bin/env python3
"""指定したウェイトの TTF を一括生成します。"""

from __future__ import annotations

import argparse
import os
import sys

import build as builder

WEIGHTS = ["Thin", "ExtraLight", "Light", "Regular", "Text",
           "Medium", "SemiBold", "Bold"]


def index_ttf(root: str) -> dict[str, str]:
    """ファイル名（小文字）-> フルパス。"""
    found: dict[str, str] = {}
    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            if fn.lower().endswith(".ttf"):
                found.setdefault(fn.lower(), os.path.join(dirpath, fn))
    return found


def sources_for(index: dict[str, str], weight: str, jp_prefix: str,
                latin_prefix: str) -> tuple[str | None, str | None, str | None]:
    ital = "Italic" if weight == "Regular" else f"{weight}Italic"
    return (
        index.get(f"{jp_prefix}-{weight}.ttf".lower()),
        index.get(f"{latin_prefix}-{weight}.ttf".lower()),
        index.get(f"{latin_prefix}-{ital}.ttf".lower()),
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", default="sources", help="元 TTF のあるディレクトリ")
    ap.add_argument("--out", default="build", help="出力先")
    ap.add_argument("--params", default="params.json")
    ap.add_argument("--family", required=True)
    ap.add_argument("--prefix", help="出力ファイル名の頭。省略時はファミリー名から作る")
    ap.add_argument("--vmetrics", default="880,-212,0")
    ap.add_argument("--font-version", default="1.000")
    ap.add_argument("--vendor-id", default="CSJP")
    ap.add_argument("--vendor-url", default="")
    ap.add_argument("--jp-prefix", default="IBMPlexSansJP")
    ap.add_argument("--latin-prefix", default="IBMPlexSansCondensed")
    ap.add_argument("--supplement-prefix", default="IBMPlexSansSC",
                    help="漢字を補うフォントのファイル名の頭")
    ap.add_argument("--no-supplement", action="store_true",
                    help="漢字の補完をしない")
    ap.add_argument("--weights", default=",".join(WEIGHTS))
    ap.add_argument("--no-auto-stem", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="ウェイトごとに詳細を出す（既定は 1 行）")
    args = ap.parse_args(argv)

    index = index_ttf(args.src)
    if not index:
        sys.exit(f"エラー: {args.src} に TTF がありません。"
                 " fetch_plex.py を先に走らせてください。")
    os.makedirs(args.out, exist_ok=True)

    prefix = args.prefix or args.family.replace(" ", "")
    built, skipped = [], []

    for weight in args.weights.split(","):
        weight = weight.strip()
        jp, latin, ital = sources_for(index, weight, args.jp_prefix,
                                      args.latin_prefix)
        if jp is None or latin is None:
            missing = [n for n, v in (("jp", jp), ("latin", latin)) if v is None]
            print(f"  !  {weight}: skipped, missing {' and '.join(missing)}")
            skipped.append(weight)
            continue

        out = os.path.join(args.out, f"{prefix}-{weight}.ttf")
        argv_one = ["--jp", jp, "--latin", latin,
                    "--params", args.params, "--family", args.family,
                    "--style", weight, "--vmetrics", args.vmetrics,
                    "--font-version", args.font_version,
                    "--vendor-id", args.vendor_id, "-o", out]
        if args.vendor_url:
            argv_one += ["--vendor-url", args.vendor_url]
        if ital:
            argv_one += ["--latin-italic", ital]
        else:
            print(f"  !  {weight}: no italic donor, .italic glyphs left as-is")
        if not args.no_supplement:
            sup = index.get(f"{args.supplement_prefix}-{weight}.ttf".lower())
            if sup:
                argv_one += ["--supplement", sup]
            else:
                print(f"  !  {weight}: no {args.supplement_prefix} donor,"
                      " simplified-only han left out")
        if not args.no_auto_stem:
            argv_one.append("--auto-stem")
        if args.verbose:
            print(f"\n[{weight}]")
        else:
            argv_one.append("--quiet")
        builder.main(argv_one)
        built.append(out)

    total = sum(os.path.getsize(x) for x in built) / 1e6
    print(f"\n== {len(built)} weights, {total:.1f} MB -> {args.out}/")
    if skipped:
        print(f"   skipped: {', '.join(skipped)}")
    if not built:
        sys.exit("エラー: 1 つもビルドできませんでした。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
