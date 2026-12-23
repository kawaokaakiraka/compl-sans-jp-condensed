#!/usr/bin/env python3
"""字形調整用の HTML を生成します。"""

from __future__ import annotations

import argparse
import json
import os
import sys

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTFont

from condense import (Params, contour_to_struct, measure_stem_auto,
                      split_contours)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import is_cjk  # noqa: E402

DEFAULT_TEXT = (
    "都市の輪郭 Compl Sans JP Condensed\n"
    "永東国語書體議鬱麤 あいうえお アイウエオ 0123456789\n"
    "高架下の小さな書店 Books & Maps 10:30–19:00"
)


def dump_glyph(glyph_set, name: str, advance: int) -> dict:
    pen = DecomposingRecordingPen(glyph_set)
    glyph_set[name].draw(pen)
    contours = []
    for contour in split_contours(pen.value):
        segs, pts = contour_to_struct(contour)
        if not pts:
            continue
        contours.append(
            {"segs": [[op, n] for op, n in segs], "pts": [[x, y] for x, y in pts]}
        )
    return {"adv": advance, "contours": contours}


def collect(jp: TTFont, lat: TTFont | None, text: str) -> dict:
    jp_cmap, jp_gs, jp_hmtx = jp.getBestCmap(), jp.getGlyphSet(), jp["hmtx"]
    if lat is not None:
        lat_cmap, lat_gs, lat_hmtx = lat.getBestCmap(), lat.getGlyphSet(), lat["hmtx"]

    glyphs, missing = {}, []
    for ch in sorted(set(text) - {"\n"}):
        cp = ord(ch)
        cjk = is_cjk(cp)
        if not cjk and lat is not None and cp in lat_cmap:
            name = lat_cmap[cp]
            g = dump_glyph(lat_gs, name, lat_hmtx[name][0])
        elif cp in jp_cmap:
            name = jp_cmap[cp]
            g = dump_glyph(jp_gs, name, jp_hmtx[name][0])
        else:
            missing.append(ch)
            continue
        g["cjk"] = cjk
        glyphs[ch] = g
    if missing:
        print("フォントに無い文字: " + "".join(missing))
    return glyphs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jp", required=True)
    ap.add_argument("--latin", help="ラテンの移植元 Condensed TTF")
    ap.add_argument("--params", help="初期値にする params.json")
    ap.add_argument("--text", default=DEFAULT_TEXT, help="サンプル文字列（改行可）")
    ap.add_argument(
        "--no-auto-stem", action="store_true",
        help="基準ステム幅を実測せず params.json の値を使う。"
        "既定では build.py --auto-stem と同じ方法で測るので、"
        "チューナーの見た目とビルド結果が一致する",
    )
    ap.add_argument("-o", "--out", default="demo.html")
    args = ap.parse_args(argv)

    jp = TTFont(args.jp)
    lat = TTFont(args.latin) if args.latin else None
    p = Params.from_json(args.params) if args.params else Params()

    upem = jp["head"].unitsPerEm
    stem_note = f"stem {p.stem * upem:.0f}u (params.json)"
    if not args.no_auto_stem:
        cm = jp.getBestCmap()
        kanji = [cm[c] for c in sorted(cm) if 0x4E00 <= c <= 0x9FFF]
        est, _ = measure_stem_auto(jp.getGlyphSet(), kanji, upem) if kanji \
            else (None, None)
        if est is None:
            print("ステム幅を測れませんでした。params.json の値を使います")
        else:
            if p.stem and abs(p.stem - est) > 0.004:
                print(f"基準ステム幅を実測値で置き換え: "
                      f"{p.stem * upem:.0f}u -> {est * upem:.0f}u"
                      f"（build.py --auto-stem と同じ値）")
            p.stem = round(est, 5)
            stem_note = f"stem {p.stem * upem:.0f}u (measured)"

    text = args.text.replace("\\n", "\n")
    data = {
        "upem": jp["head"].unitsPerEm,
        "ascender": jp["hhea"].ascender,
        "descender": jp["hhea"].descender,
        "lines": text.split("\n"),
        "glyphs": collect(jp, lat, text),
        "params": {
            "width": p.width,
            "height": p.height,
            "counter_x": p.counter_x,
            "counter_y": p.counter_y,
            "face": p.face,
            "stem": p.stem,
            "stem_comp": p.stem_comp,
            "min_counter": p.min_counter,
            "gravity": p.gravity,
            "center_x": p.center_x,
            "center_y": p.center_y,
            "advance": p.advance if p.advance is not None else p.width,
            "latin_scale": p.latin_scale,
        },
        "source": {
            "jp": os.path.basename(args.jp),
            "latin": os.path.basename(args.latin) if args.latin else None,
            "stem": stem_note,
        },
    }

    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "tuner.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False))

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"{len(data['glyphs'])} 字を書き出しました -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
