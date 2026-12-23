#!/usr/bin/env python3
"""ファミリー内の名称とメタデータを検査します。"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict

from fontTools.ttLib import TTFont

RIBBI = {"Regular", "Italic", "Bold", "Bold Italic"}


NAME_IDS = (1, 2, 4, 6, 16, 17)


def platform_mismatch(name) -> list[str]:
    """Mac レコードと Windows レコードで内容が違う nameID を返す。"""
    bad = []
    for nid in NAME_IDS:
        mac = name.getName(nid, 1, 0, 0)
        win = name.getName(nid, 3, 1, 0x409)
        if mac is None or win is None:
            continue
        if mac.toUnicode() != win.toUnicode():
            bad.append(f"nameID {nid}: mac='{mac.toUnicode()}' win='{win.toUnicode()}'")
    return bad


def load(path: str) -> dict:
    f = TTFont(path, lazy=True)
    n, os2, head = f["name"], f["OS/2"], f["head"]
    info = dict(
        path=path,
        family=n.getDebugName(1), sub=n.getDebugName(2),
        typo_family=n.getDebugName(16), typo_sub=n.getDebugName(17),
        ps=n.getDebugName(6), full=n.getDebugName(4),
        weight=os2.usWeightClass, width=os2.usWidthClass,
        fs=os2.fsSelection, mac=head.macStyle,
        typo=(os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap),
        upem=head.unitsPerEm, nglyphs=f["maxp"].numGlyphs,
        os2_version=os2.version, name_mismatch=platform_mismatch(n),
        vendor=os2.achVendID, version=n.getDebugName(5),
        copyright=n.getDebugName(0), vendor_url=n.getDebugName(11),
    )
    f.close()
    return info


def check(fonts: list[dict]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    # インストールできるか
    by_family = defaultdict(list)
    for x in fonts:
        by_family[x["family"]].append(x)
    for family, group in by_family.items():
        if len(group) == 1:
            continue
        subs = [x["sub"] for x in group]
        extra = [s for s in subs if s not in RIBBI]
        if extra or len(set(subs)) != len(subs):
            names = ", ".join(f"{x['sub']}" for x in group)
            errors.append(
                f"nameID 1 '{family}' に {len(group)} 個が同居（{names}）。"
                " RIBBI の 4 つ以外は nameID 1 を分けないと"
                " Windows でインストール時に上書きし合う")

    dup = [p for p, c in Counter(x["ps"] for x in fonts).items() if c > 1]
    if dup:
        errors.append(f"PostScript 名が重複: {dup}")

    dup_full = [p for p, c in Counter(x["full"] for x in fonts).items() if c > 1]
    if dup_full:
        errors.append(f"フルネーム（nameID 4）が重複: {dup_full}")

    # ファミリーとしての一貫性
    for key, label in (("upem", "upem"), ("typo", "typo メトリクス"),
                       ("width", "usWidthClass")):
        values = {x[key] for x in fonts}
        if len(values) > 1:
            errors.append(f"{label} がファミリー内で不揃い: {values}")

    typo_families = {x["typo_family"] for x in fonts if x["typo_family"]}
    if len(typo_families) > 1:
        errors.append(f"nameID 16 が不揃い: {typo_families}")

    weights = [x["weight"] for x in fonts]
    if len(set(weights)) != len(weights):
        errors.append(f"usWeightClass が重複: "
                      f"{[w for w, c in Counter(weights).items() if c > 1]}")

    # スタイルのビット
    for x in fonts:
        style = x["typo_sub"] or x["sub"] or ""
        is_bold = style == "Bold" or style == "Bold Italic"
        is_ital = style.endswith("Italic")
        if bool(x["mac"] & 1) != is_bold:
            errors.append(f"{x['path']}: macStyle のボールドビットが '{style}' と不一致")
        if bool(x["fs"] & (1 << 0)) != is_ital:
            errors.append(f"{x['path']}: fsSelection のイタリックビットが不一致")
        if not x["fs"] & (1 << 7):
            warnings.append(f"{x['path']}: USE_TYPO_METRICS が立っていない"
                            "（環境によって行の高さが変わる）")

    for x in fonts:
        for bad in x["name_mismatch"]:
            errors.append(f"{x['path']}: mac と win で名前が違う（{bad}）")
        if x["os2_version"] < 4 and x["fs"] & (1 << 7):
            errors.append(f"{x['path']}: USE_TYPO_METRICS は OS/2 version 4 以降"
                          f"でしか有効でないのに version {x['os2_version']}")

    counts = {x["nglyphs"] for x in fonts}
    if len(counts) > 1:
        warnings.append(f"グリフ数がウェイトで違う: {sorted(counts)}")

    # OFL: 予約フォント名を派生物の名前に使っていないか
    for x in fonts:
        for label, val in (("nameID 1", x["family"]), ("nameID 4", x["full"]),
                           ("nameID 16", x["typo_family"]), ("PostScript 名", x["ps"])):
            low = (val or "").lower()
            if "ibm" in low or "plex" in low:
                errors.append(f"{x['path']}: {label} に 'IBM' / 'Plex' が入っている"
                              f"（OFL 予約フォント名）: {val!r}")

    # 由来とメタデータ
    for x in fonts:
        if "IBM" not in (x["copyright"] or ""):
            warnings.append(f"{x['path']}: nameID 0 に元フォント（IBM）の著作権表記がない")
        if (x["vendor"] or "").strip() in ("", "IBM", "NONE", "UKWN"):
            warnings.append(f"{x['path']}: achVendID が未設定 / 'IBM' のまま: {x['vendor']!r}")
        if not x["version"] or x["version"] in ("Version 0.000", "Version 1.0"):
            warnings.append(f"{x['path']}: バージョン文字列（nameID 5）が未設定: {x['version']!r}")
        url = (x["vendor_url"] or "")
        if "ibm" in url.lower() or "plex" in url.lower():
            warnings.append(f"{x['path']}: nameID 11（不具合報告先）が元フォントのまま: {url!r}")

    return errors, warnings


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("fonts", nargs="+")
    args = ap.parse_args(argv)

    fonts = sorted((load(p) for p in args.fonts), key=lambda x: x["weight"])

    print(f"{'nameID 1':<36} {'ID2':<12} {'ID17':<11} {'wt':>4}")
    for x in fonts:
        print(f"{x['family']:<36} {x['sub']:<12} "
              f"{str(x['typo_sub'] or '-'):<11} {x['weight']:>4}")

    errors, warnings = check(fonts)
    for w in warnings:
        print(f"\n警告: {w}")
    for e in errors:
        print(f"\nエラー: {e}")

    if errors:
        print(f"\n{len(errors)} 件の問題があります")
        return 1
    print(f"\n{len(fonts)} ウェイト、問題なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
