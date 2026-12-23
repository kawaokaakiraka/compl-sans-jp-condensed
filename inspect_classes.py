#!/usr/bin/env python3
"""グリフの分類と GSUB の置換経路を表示します。"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict

from fontTools.ttLib import TTFont

import build as B


def lookup_features(font: TTFont) -> dict[int, set[str]]:
    gsub = font.get("GSUB")
    out: dict[int, set[str]] = defaultdict(set)
    if gsub is None or gsub.table.FeatureList is None:
        return out
    for rec in gsub.table.FeatureList.FeatureRecord:
        for i in rec.Feature.LookupListIndex:
            out[i].add(rec.FeatureTag)
    return out


def producers(font: TTFont) -> dict[str, set[str]]:
    """グリフ名 -> それを出力する GSUB フィーチャのタグ。"""
    gsub = font.get("GSUB")
    out: dict[str, set[str]] = defaultdict(set)
    if gsub is None or gsub.table.LookupList is None:
        return out
    feats = lookup_features(font)
    every = set(font.getGlyphOrder())
    for i, lookup in enumerate(gsub.table.LookupList.Lookup):
        tags = feats.get(i) or {f"(lookup {i})"}
        for st in lookup.SubTable:
            for g in B._subtable_outputs(st, every):
                out[g] |= tags
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jp", required=True)
    ap.add_argument("--latin")
    ap.add_argument("--latin-italic", help="イタリックの移植元。渡すと .italic の分を除外して表示")
    ap.add_argument("-n", type=int, default=8, help="各グループの例示数")
    args = ap.parse_args(argv)

    jp = TTFont(args.jp)
    upem = jp["head"].unitsPerEm
    lat = TTFont(args.latin) if args.latin else None

    B.R.reset()
    cjk, latin, _ = B.classify(
        jp, upem,
        donor_cmap=lat.getBestCmap() if lat else None,
        donor_names=frozenset(lat.getGlyphOrder()) if lat else frozenset(),
    )

    for row in B.R.rows:
        print(row)

    order = jp.getGlyphOrder()
    hmtx = jp["hmtx"]
    unknown = [g for g in order if g not in cjk and g not in latin and g != ".notdef"]
    if args.latin_italic:
        it = frozenset(TTFont(args.latin_italic).getGlyphOrder())
        before = len(unknown)
        unknown = [g for g in unknown
                   if not (g.endswith(".italic") and g[: -len(".italic")] in it)]
        print(f"（イタリック移植元で解決できる {before - len(unknown)} を除外）")
    src = producers(jp)
    donor_names = frozenset(lat.getGlyphOrder()) if lat else frozenset()

    print(f"\n=== 未分類 {len(unknown)} グリフ ===")
    groups: dict[tuple, list[str]] = defaultdict(list)
    for g in unknown:
        tags = tuple(sorted(src.get(g, ())))[:3] or ("(GSUB から辿れない)",)
        groups[(tags, hmtx[g][0])].append(g)

    for (tags, adv), names in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        in_donor = sum(1 for n in names if n in donor_names)
        print(f"\n{len(names):>6}  送り幅 {adv:>4}  {' '.join(tags)}"
              f"{f'   移植元に同名 {in_donor}' if in_donor else ''}")
        print("        " + "  ".join(names[: args.n]))

    print(f"\n=== 送り幅の分布（未分類） ===")
    for adv, n in Counter(hmtx[g][0] for g in unknown).most_common(10):
        print(f"  {adv:>5}: {n}")

    if lat is not None:
        print(f"\n=== ラテン側の同名照合 ===")
        reach = B.gsub_closure(jp, latin, blocked=cjk)
        extra = reach - latin
        hit = {g for g in extra if g in donor_names}
        print(f"  ラテンから GSUB で到達: {len(extra)}")
        print(f"  うち移植元に同名あり  : {len(hit)}")
        miss = sorted(extra - hit)[: args.n * 2]
        if miss:
            print(f"  同名が無くて落ちた例  : {'  '.join(miss)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
