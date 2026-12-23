#!/usr/bin/env python3
"""和文の長体化と欧文の置換を行い、TTF を出力します。"""

from __future__ import annotations

import argparse
import os
import sys
import unicodedata

from fontTools.otlLib.builder import buildAnchor, buildLookup, buildMarkBasePosSubtable
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as ot

from condense import (Params, auto_stem, condense_outline, contour_to_struct,
                      counter_widths, glyph_orientation, make_stem_map,
                      measure_stem_auto, split_contours)

AUTO = object()  # --auto-stem を引数なしで指定したときの印


class Report:
    """出力をためて最後にまとめて出す。"""

    def __init__(self):
        self.rows: list[str] = []
        self.warns: list[str] = []
        self.facts: dict[str, str] = {}
        self.label = ""

    def reset(self):
        self.rows.clear(); self.warns.clear(); self.facts.clear()
        self.label = ""

    def row(self, text: str):
        self.rows.append(text)

    def warn(self, text: str):
        self.warns.append(text)

    def fact(self, key: str, text: str):
        """1 行モードで出す短い値。"""
        self.facts[key] = text

    def render(self, style: str, out_path: str, verbose: bool):
        name = os.path.basename(out_path)
        if style == "quiet":
            bits = "  ".join(f"{k} {v}" for k, v in self.facts.items())
            print(f"OK  {self.label:<11} {bits}  -> {name}")
        else:
            for r in self.rows:
                print(f"   {r}")
        for w in self.warns:
            print(f"  !  {w}")
        if style != "quiet":
            print(f"  OK -> {out_path}")
        del verbose


R = Report()


# 文字種の判定

CJK_RANGES = [
    (0x2E80, 0x2FDF),  # 部首・康熙部首
    (0x3000, 0x303F),  # CJK 約物
    (0x3040, 0x30FF),  # かな
    (0x3190, 0x319F),  # 漢文用
    (0x31C0, 0x31FF),  # 筆画・拡張かな
    (0x3200, 0x33FF),  # 囲み・互換
    (0x3400, 0x4DBF),  # 拡張 A
    (0x4E00, 0x9FFF),  # 統合漢字
    (0xF900, 0xFAFF),  # 互換漢字
    (0xFE10, 0xFE1F),  # 縦書き約物
    (0xFE30, 0xFE4F),  # CJK 互換形
    (0xFF00, 0xFFEF),  # 全角・半角形
    (0x1F200, 0x1F2FF),
    (0x20000, 0x3FFFF),  # 拡張 B 以降
]


def is_cjk(cp: int) -> bool:
    return any(lo <= cp <= hi for lo, hi in CJK_RANGES)


def _subtable_outputs(st, seed: set[str]) -> set[str]:
    """1 つの GSUB サブテーブルで seed から出てくるグリフ名。"""
    out: set[str] = set()
    kind = getattr(st, "LookupType", None)

    if hasattr(st, "ExtSubTable"):  # Extension
        return _subtable_outputs(st.ExtSubTable, seed)

    mapping = getattr(st, "mapping", None)
    if mapping is not None:  # Single / Multiple
        for src, dst in mapping.items():
            if src in seed:
                out.update([dst] if isinstance(dst, str) else dst)

    alts = getattr(st, "alternates", None)
    if alts is not None:  # Alternate
        for src, dsts in alts.items():
            if src in seed:
                out.update(dsts)

    ligs = getattr(st, "ligatures", None)
    if ligs is not None:  # Ligature
        for first, entries in ligs.items():
            if first not in seed:
                continue
            for lig in entries:
                if all(c in seed for c in lig.Component):
                    out.add(lig.LigGlyph)

    subst = getattr(st, "Substitute", None)  # ReverseChainSingle
    cov = getattr(st, "Coverage", None)
    if subst is not None and cov is not None:
        for src, dst in zip(cov.glyphs, subst):
            if src in seed:
                out.add(dst)

    del kind
    return out


def gsub_closure(font: TTFont, seed: set[str], blocked=frozenset()) -> set[str]:
    """seed から GSUB で到達できるグリフを集める。"""
    gsub = font.get("GSUB")
    if gsub is None or gsub.table.LookupList is None:
        return set(seed) - set(blocked)
    lookups = gsub.table.LookupList.Lookup
    cur = set(seed) - set(blocked)
    while True:
        found: set[str] = set()
        for lookup in lookups:
            for st in lookup.SubTable:
                found |= _subtable_outputs(st, cur)
        new = found - cur - set(blocked)
        if not new:
            return cur
        cur |= new


def classify(font: TTFont, upem: int, donor_cmap=None, donor_names=frozenset()):
    """(和文グリフ, 移植するラテン, cmap) を返す。"""
    cmap = font.getBestCmap()
    hmtx = font["hmtx"]
    cjk_seed: set[str] = set()
    latin_seed: set[str] = set()

    for cp, name in cmap.items():
        if is_cjk(cp):
            cjk_seed.add(name)          # 全角形などは移植元にあっても和文
        elif donor_cmap is None:
            latin_seed.add(name)        # 移植元が無いときはレンジ判定に頼る
        else:
            (latin_seed if cp in donor_cmap else cjk_seed).add(name)

    from_cmap = len(cjk_seed)
    cjk_names = gsub_closure(font, cjk_seed, blocked=latin_seed)
    from_gsub = len(cjk_names) - from_cmap

    latin_names = gsub_closure(font, latin_seed, blocked=cjk_seed | cjk_names)
    latin_names = latin_seed | {g for g in latin_names if g in donor_names}
    latin_gsub = len(latin_names) - len(latin_seed)

    known = cjk_names | latin_names
    by_width = 0
    for name in font.getGlyphOrder():
        if name in known or name == ".notdef":
            continue
        if hmtx[name][0] == upem:
            cjk_names.add(name)
            by_width += 1

    leftover = len(font.getGlyphOrder()) - len(cjk_names) - len(latin_names) - 1
    R.row(f"glyphs   cjk {len(cjk_names)} (cmap {from_cmap} gsub {from_gsub}"
          f" fullwidth {by_width})   latin {len(latin_names)}"
          f" (cmap {len(latin_seed)} gsub {latin_gsub})"
          + (f"   unclassified {leftover}" if leftover > 0 else ""))
    R.fact("cjk", str(len(cjk_names)))
    return cjk_names, latin_names, cmap


# グリフ入出力


def record_all(font: TTFont) -> dict[str, list]:
    """全グリフをデコンポーズして記録する。"""
    gs = font.getGlyphSet()
    out = {}
    for name in font.getGlyphOrder():
        pen = DecomposingRecordingPen(gs)  # 合成グリフはここで展開される
        gs[name].draw(pen)
        out[name] = pen.value
    return out


def scale_outline(value, s: float, sy: float | None = None):
    """s で横、sy で縦を拡縮する。"""
    sy = s if sy is None else sy
    if s == 1.0 and sy == 1.0:
        return value
    rec = RecordingPen()
    tp = TransformPen(rec, (s, 0, 0, sy, 0, 0))
    for op, args in value:
        getattr(tp, op)(*args)
    return rec.value


def write_glyph(font: TTFont, name: str, value, advance: int) -> None:
    pen = TTGlyphPen(None)
    for op, args in value:
        getattr(pen, op)(*args)
    glyph = pen.glyph()
    font["glyf"][name] = glyph
    glyph.recalcBounds(font["glyf"])
    lsb = glyph.xMin if glyph.numberOfContours else 0
    font["hmtx"][name] = (max(0, int(round(advance))), int(lsb))


# palt の補正

PROP_FEATURES = {"palt", "halt"}


def _scale_pos_subtable(st, ratio: float) -> int:
    if hasattr(st, "ExtSubTable"):
        return _scale_pos_subtable(st.ExtSubTable, ratio)
    values = getattr(st, "Value", None)
    if values is None:
        return 0
    if not isinstance(values, list):
        values = [values]
    n = 0
    for v in values:
        if v is None:
            continue
        for attr in ("XAdvance", "XPlacement"):
            cur = getattr(v, attr, None)
            if cur:
                setattr(v, attr, int(round(cur * ratio)))
                n += 1
    return n


def scale_prop_metrics(font: TTFont, ratio: float) -> int:
    """palt / halt の補正値を送り幅の比率に合わせる。"""
    gpos = font.get("GPOS")
    if gpos is None or ratio == 1.0:
        return 0
    table = gpos.table
    if table.FeatureList is None or table.LookupList is None:
        return 0
    indices: set[int] = set()
    for rec in table.FeatureList.FeatureRecord:
        if rec.FeatureTag in PROP_FEATURES:
            indices.update(rec.Feature.LookupListIndex)
    n = 0
    for i in sorted(indices):
        for st in table.LookupList.Lookup[i].SubTable:
            n += _scale_pos_subtable(st, ratio)
    return n


# 縦メトリクス


_REF_LOW = "gpyjqQ,"
_REF_HIGH = "bdfhklÁÀÉあ日国"


def ref_extent(font: TTFont, chars: str):
    """代表字の上下の端と、それを出している字。"""
    from fontTools.pens.boundsPen import BoundsPen

    cmap = font.getBestCmap()
    gs = font.getGlyphSet()
    lo = hi = 0
    lo_ch = hi_ch = ""
    for ch in chars:
        name = cmap.get(ord(ch))
        if name is None:
            continue
        bp = BoundsPen(gs)
        gs[name].draw(bp)
        if not bp.bounds:
            continue
        if bp.bounds[1] < lo:
            lo, lo_ch = bp.bounds[1], ch
        if bp.bounds[3] > hi:
            hi, hi_ch = bp.bounds[3], ch
    return int(lo), int(hi), lo_ch, hi_ch


def vmetrics_of(font: TTFont, upem: int) -> tuple[float, float, float, bool]:
    os2, hhea = font["OS/2"], font["hhea"]
    return (
        (os2.sTypoAscender - os2.sTypoDescender + os2.sTypoLineGap) / upem,
        (hhea.ascender - hhea.descender + hhea.lineGap) / upem,
        (os2.usWinAscent + os2.usWinDescent) / upem,
        bool(os2.fsSelection & (1 << 7)),
    )


def set_vmetrics(font: TTFont, asc: int, desc: int, gap: int, tight_win: bool) -> None:
    """三組の縦メトリクスを揃え、USE_TYPO_METRICS を立てる。"""
    os2, hhea = font["OS/2"], font["hhea"]
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = asc, desc, gap
    hhea.ascender, hhea.descender, hhea.lineGap = asc, desc, gap
    if os2.version < 4:
        os2.version = 4
    os2.fsSelection |= 1 << 7  # USE_TYPO_METRICS
    if tight_win:
        os2.usWinAscent, os2.usWinDescent = asc, abs(desc)
    else:
        os2.usWinAscent = max(asc, os2.usWinAscent)
        os2.usWinDescent = max(abs(desc), os2.usWinDescent)


# 名前・メタ


RIBBI = {"Regular", "Italic", "Bold", "Bold Italic"}


def split_style(style: str) -> tuple[str, bool]:
    """スタイル名を (ウェイト, イタリックか) に割る。"""
    s = " ".join(style.split())
    italic = s.lower().endswith("italic")
    if italic:
        s = s[: -len("italic")].strip()
    return (s or "Regular"), italic


def set_names(font: TTFont, family: str, style: str, note: str, version: str) -> None:
    """RIBBI に収まらないウェイトはレガシーのファミリー名を分ける。"""
    weight, italic = split_style(style)
    if italic:
        full_style = "Italic" if weight == "Regular" else f"{weight} Italic"
    else:
        full_style = weight

    if full_style in RIBBI:
        legacy_family, legacy_sub = family, full_style
    else:
        legacy_family = f"{family} {weight}"
        legacy_sub = "Italic" if italic else "Regular"

    values = {
        1: legacy_family,
        2: legacy_sub,
        3: f"{family}; {full_style}; {version}",
        4: f"{family} {full_style}",
        6: f"{family}-{full_style}".replace(" ", ""),
        10: note,
    }
    if legacy_family != family or legacy_sub != full_style:
        values[16] = family      # 同じなら 16/17 は入れないのが仕様
        values[17] = full_style

    name = font["name"]
    for rec in list(name.names):
        if rec.nameID in (1, 2, 3, 4, 6, 10, 16, 17):
            name.names.remove(rec)
    for nid, value in values.items():
        name.setName(value, nid, 3, 1, 0x409)
        name.setName(value, nid, 1, 0, 0)

    bold = weight == "Bold"
    head, os2 = font["head"], font["OS/2"]
    head.macStyle = (head.macStyle & ~0b11) | (bold << 0) | (italic << 1)
    os2.fsSelection &= ~((1 << 0) | (1 << 5) | (1 << 6))  # ITALIC / BOLD / REGULAR
    if italic:
        os2.fsSelection |= 1 << 0
    if bold:
        os2.fsSelection |= 1 << 5
    if not italic and not bold:
        os2.fsSelection |= 1 << 6

    R.label = full_style
    R.row(f"name     [1]{legacy_family}  [2]{legacy_sub}"
          + (f"  [17]{full_style}" if 16 in values else "")
          + f"  [ps]{values[6]}")


def set_width_class(font: TTFont, ratio: float) -> None:
    if ratio <= 0.68:
        wc = 2
    elif ratio <= 0.80:
        wc = 3
    elif ratio <= 0.91:
        wc = 4
    else:
        wc = 5
    font["OS/2"].usWidthClass = wc


def set_font_version(font: TTFont, version: str) -> None:
    """nameID 5 と head.fontRevision を版数に合わせる。"""
    try:
        rev = float(version)
    except ValueError:
        sys.exit(f"エラー: --font-version は数値で（例 1.000）: {version!r}")
    font["head"].fontRevision = round(rev, 3)
    text = f"Version {version}"
    name = font["name"]
    for rec in [r for r in name.names if r.nameID == 5]:
        name.names.remove(rec)
    name.setName(text, 5, 3, 1, 0x409)
    name.setName(text, 5, 1, 0, 0)


def set_vendor(font: TTFont, vendor_id: str, url: str) -> None:
    """achVendID と nameID 11 を差し替える。"""
    font["OS/2"].achVendID = (vendor_id + "    ")[:4]
    if not url:
        R.warn("--vendor-url not set; nameID 11 still points at the source vendor")
        return
    name = font["name"]
    for rec in [r for r in name.names if r.nameID == 11]:
        name.names.remove(rec)
    name.setName(url, 11, 3, 1, 0x409)
    name.setName(url, 11, 1, 0, 0)


# グリフの追加


class GlyphAppender:
    """グリフを末尾に足していく。"""

    def __init__(self, font: TTFont, suffix: str):
        self.font = font
        self.suffix = suffix
        self.order = list(font.getGlyphOrder())
        self.taken = set(self.order)
        self.new: list[str] = []
        self.asc = font["OS/2"].sTypoAscender

    def add(self, hint: str, value, advance: float, vmetric=None) -> str:
        if len(self.order) + len(self.new) >= 0xFFFF:
            sys.exit(f"エラー: グリフ数が上限 65535 を超えます（{hint} を足すところ）")
        name, n = hint, 1
        while name in self.taken:  # cmap に載っていない同名グリフがあることがある
            name, n = f"{hint}{self.suffix}{n}", n + 1
        self.taken.add(name)
        pen = TTGlyphPen(None)
        for op, args in value:
            getattr(pen, op)(*args)
        glyph = pen.glyph()
        glyf = self.font["glyf"]
        glyph.recalcBounds(glyf)
        glyf.glyphs[name] = glyph
        ink = glyph.numberOfContours > 0
        self.font["hmtx"][name] = (max(0, int(round(advance))), glyph.xMin if ink else 0)
        if "vmtx" in self.font:
            upem = self.font["head"].unitsPerEm
            self.font["vmtx"][name] = vmetric or (upem, self.asc - glyph.yMax if ink else 0)
        self.new.append(name)
        return name

    def commit(self) -> list[str]:
        if self.new:
            self.font.setGlyphOrder(self.order + self.new)
        return self.new


def decomposed(glyph_set, name: str):
    rec = DecomposingRecordingPen(glyph_set)
    glyph_set[name].draw(rec)
    return rec.value


def map_codepoints(font: TTFont, mapping: dict[int, str]) -> None:
    """Unicode の cmap 全部に mapping を入れる。"""
    if not mapping:
        return
    cmap = font["cmap"]
    tables = [t for t in cmap.tables if t.isUnicode() and t.format != 14]
    if any(cp > 0xFFFF for cp in mapping) and not any(t.format == 12 for t in tables):
        from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
        t12 = CmapSubtable.newSubtable(12)
        t12.platformID, t12.platEncID, t12.language = 3, 10, 0
        t12.cmap = dict(font.getBestCmap())
        cmap.tables.append(t12)
        tables.append(t12)
    for t in tables:
        bmp_only = t.format in (0, 4, 6)
        for cp, name in mapping.items():
            if cp <= 0xFFFF or not bmp_only:
                t.cmap[cp] = name


def is_pua(cp: int) -> bool:
    return 0xE000 <= cp <= 0xF8FF or cp >= 0xF0000


# 漢字の補完

HAN_RANGES = [
    (0x3400, 0x4DBF),    # 拡張 A
    (0x4E00, 0x9FFF),    # 統合漢字
    (0xF900, 0xFAFF),    # 互換漢字
    (0x20000, 0x3FFFF),  # 拡張 B 以降
]


def is_han(cp: int) -> bool:
    return any(lo <= cp <= hi for lo, hi in HAN_RANGES)


def add_supplement(font: TTFont, sup: TTFont) -> list[str]:
    """sup にあって font に無い漢字を font へ足し、足したグリフ名を返す。"""
    have = font.getBestCmap()
    sup_cmap = sup.getBestCmap()
    cps = sorted(cp for cp in sup_cmap if is_han(cp) and cp not in have)
    gs, sup_hmtx = sup.getGlyphSet(), sup["hmtx"]
    sup_vmtx = sup["vmtx"] if "vmtx" in sup else None
    app = GlyphAppender(font, ".sc")
    by_cp: dict[int, str] = {}
    for cp in cps:
        src = sup_cmap[cp]
        hint = f"uni{cp:04X}" if cp <= 0xFFFF else f"u{cp:05X}"
        by_cp[cp] = app.add(hint, decomposed(gs, src), sup_hmtx[src][0],
                            sup_vmtx[src] if sup_vmtx is not None else None)
    app.commit()
    map_codepoints(font, by_cp)
    return list(by_cp.values())


def add_supported_language(font: TTFont, tag: str) -> bool:
    """meta テーブルの slng に言語を足す。"""
    if "meta" not in font:
        return False
    data = font["meta"].data
    langs = [s.strip() for s in (data.get("slng") or data.get("dlng") or "").split(",")
             if s.strip()]
    if tag not in langs:
        langs.append(tag)
    data["slng"] = ", ".join(langs)
    return True


# 結合記号の位置合わせ


NameMap = dict


def _real(st):
    return st.ExtSubTable if hasattr(st, "ExtSubTable") else st


def extract_mark_attachments(donor: TTFont, names: NameMap, scale: float):
    """donor の mark フィーチャを、出力側の名前に読み替えて取り出す。"""
    gpos = donor.get("GPOS")
    if gpos is None:
        return []
    t = gpos.table
    indices = sorted({i for r in t.FeatureList.FeatureRecord if r.FeatureTag == "mark"
                      for i in r.Feature.LookupListIndex})

    def xy(a):
        return round(a.XCoordinate * scale), round(a.YCoordinate * scale)

    out = []
    for li in indices:
        marks: dict = {}
        bases: dict = {}
        for si, st in enumerate(t.LookupList.Lookup[li].SubTable):
            st = _real(st)
            if type(st).__name__ != "MarkBasePos" or st.Format != 1:
                continue
            for g, rec in zip(st.MarkCoverage.glyphs, st.MarkArray.MarkRecord):
                for target in names.get(g, ()):
                    marks[target] = (f"{li}.{si}.{rec.Class}", xy(rec.MarkAnchor))
            for g, rec in zip(st.BaseCoverage.glyphs, st.BaseArray.BaseRecord):
                for target in names.get(g, ()):
                    for k, a in enumerate(rec.BaseAnchor):
                        if a is not None:
                            bases.setdefault(target, {})[f"{li}.{si}.{k}"] = xy(a)
        used = {c for c, _ in marks.values()}
        bases = {g: {c: v for c, v in cls.items() if c in used} for g, cls in bases.items()}
        bases = {g: cls for g, cls in bases.items() if cls}
        if marks and bases:
            out.append((marks, bases))
    return out


def add_feature(table, tag: str, lookup_indices: list) -> None:
    """GSUB/GPOS にフィーチャを足し、全スクリプト・全言語から参照させる。"""
    records = table.FeatureList.FeatureRecord
    existing = [r for r in records if r.FeatureTag == tag]
    if existing:
        for r in existing:
            r.Feature.LookupListIndex = sorted(set(r.Feature.LookupListIndex) | set(lookup_indices))
            r.Feature.LookupCount = len(r.Feature.LookupListIndex)
        return
    rec = ot.FeatureRecord()
    rec.FeatureTag = tag
    rec.Feature = ot.Feature()
    rec.Feature.FeatureParams = None
    rec.Feature.LookupListIndex = list(lookup_indices)
    rec.Feature.LookupCount = len(lookup_indices)
    old = list(records)
    if getattr(table, "FeatureVariations", None) is not None:
        new = old + [rec]
    else:
        new = sorted(old + [rec], key=lambda r: r.FeatureTag)
    pos = {id(r): i for i, r in enumerate(new)}
    remap = {i: pos[id(r)] for i, r in enumerate(old)}
    table.FeatureList.FeatureRecord = new
    table.FeatureList.FeatureCount = len(new)
    for srec in table.ScriptList.ScriptRecord:
        systems = [srec.Script.DefaultLangSys] + [lr.LangSys for lr in srec.Script.LangSysRecord]
        for ls in systems:
            if ls is None:
                continue
            ls.FeatureIndex = sorted([remap[i] for i in ls.FeatureIndex] + [pos[id(rec)]])
            ls.FeatureCount = len(ls.FeatureIndex)
            if ls.ReqFeatureIndex != 0xFFFF:
                ls.ReqFeatureIndex = remap[ls.ReqFeatureIndex]


def add_mark_feature(font: TTFont, attachments) -> tuple:
    """取り出した (marks, bases) を GPOS の mark として足す。"""
    gpos = font["GPOS"].table
    glyph_map = font.getReverseGlyphMap()
    lookups = gpos.LookupList.Lookup
    new_indices, n_marks, n_bases = [], set(), set()
    for marks, bases in attachments:
        ids = {c: i for i, c in enumerate(sorted({c for c, _ in marks.values()}))}
        m = {g: (ids[c], buildAnchor(*v)) for g, (c, v) in marks.items()}
        b = {g: {ids[c]: buildAnchor(*v) for c, v in cls.items()} for g, cls in bases.items()}
        lookups.append(buildLookup([buildMarkBasePosSubtable(m, b, glyph_map)]))
        new_indices.append(len(lookups) - 1)
        n_marks |= set(marks)
        n_bases |= set(bases)
    gpos.LookupList.LookupCount = len(lookups)
    add_feature(gpos, "mark", new_indices)
    return len(new_indices), len(n_marks), len(n_bases)


def donor_glyph_classes(donor: TTFont, names: NameMap) -> dict:
    gdef = donor.get("GDEF")
    if gdef is None or gdef.table.GlyphClassDef is None:
        return {}
    out = {}
    for g, cls in gdef.table.GlyphClassDef.classDefs.items():
        for target in names.get(g, ()):
            out[target] = cls
    return out


_DEFAULT_IGNORABLE_MN = [(0x034F, 0x034F), (0x17B4, 0x17B5), (0x180B, 0x180D),
                         (0xFE00, 0xFE0F), (0xE0100, 0xE01EF)]


def is_combining(cp: int) -> bool:
    """HarfBuzz が GDEF の無いフォントで結合記号として扱う文字か。"""
    if any(lo <= cp <= hi for lo, hi in _DEFAULT_IGNORABLE_MN):
        return False
    return unicodedata.category(chr(cp)) == "Mn"


def build_glyph_classes(font: TTFont, donor_classes: dict) -> None:
    """GDEF の GlyphClassDef を作る。"""
    if "GDEF" in font and font["GDEF"].table.GlyphClassDef is not None:
        font["GDEF"].table.GlyphClassDef.classDefs.update(donor_classes)
        return
    spacing_use: set[str] = set()
    combining_use: set[str] = set()
    for cp, g in font.getBestCmap().items():
        (combining_use if is_combining(cp) else spacing_use).add(g)
    classes = {g: 1 for g in font.getGlyphOrder()}
    for g in combining_use - spacing_use:
        classes[g] = 3
    for g, cls in donor_classes.items():
        if not (cls == 3 and g in spacing_use):  # 合字（2）などはそのまま使う
            classes[g] = cls
    fixed = spacing_use | combining_use | set(donor_classes)
    sources: dict[str, set[str]] = {}
    gsub = font.get("GSUB")
    if gsub is not None:
        for lk in gsub.table.LookupList.Lookup:
            for st in lk.SubTable:
                for src, dst in (getattr(_real(st), "mapping", None) or {}).items():
                    if isinstance(dst, str) and dst not in fixed:
                        sources.setdefault(dst, set()).add(src)
    for _ in range(3):
        for dst, srcs in sources.items():
            classes[dst] = 3 if all(classes.get(s) == 3 for s in srcs) else 1
    table = ot.GDEF()
    table.Version = 0x00010000
    table.GlyphClassDef = ot.GlyphClassDef()
    table.GlyphClassDef.classDefs = classes
    table.AttachList = table.LigCaretList = table.MarkAttachClassDef = None
    gdef = newTable("GDEF")
    gdef.table = table
    font["GDEF"] = gdef


def add_single_subst(font: TTFont, feature: str, mapping: dict) -> bool:
    """feature の単一置換ルックアップに mapping を足す（ital に新しい字を登録する用）。"""
    gsub = font.get("GSUB")
    if gsub is None or not mapping:
        return False
    t = gsub.table
    for r in t.FeatureList.FeatureRecord:
        if r.FeatureTag != feature:
            continue
        for li in r.Feature.LookupListIndex:
            for st in t.LookupList.Lookup[li].SubTable:
                st = _real(st)
                if type(st).__name__ == "SingleSubst":
                    st.mapping.update(mapping)
                    return True
    return False


# サイズ


def share_duplicate_outlines(font: TTFont) -> int:
    """平行移動すると重なる輪郭を、最初の 1 つを参照する合成グリフにする。"""
    glyf = font["glyf"]
    first: dict = {}
    shared = 0
    for name in font.getGlyphOrder():
        g = glyf[name]
        if g.numberOfContours <= 0:
            continue
        coords = g.coordinates
        x0, y0 = coords[0]
        key = (tuple(g.endPtsOfContours), bytes(f & 1 for f in g.flags),
               tuple((x - x0, y - y0) for x, y in coords))
        if key not in first:
            first[key] = (name, x0, y0)
            continue
        base, bx, by = first[key]
        pen = TTGlyphPen(glyf)
        pen.addComponent(base, (1, 0, 0, 1, x0 - bx, y0 - by))
        comp = pen.glyph()
        comp.recalcBounds(glyf)
        glyf.glyphs[name] = comp
        shared += 1
    return shared


def drop_glyph_names(font: TTFont) -> None:
    """post を format 3 にしてグリフ名を持たない。"""
    post = font["post"]
    post.formatType = 3.0
    for attr in ("extraNames", "mapping"):
        if hasattr(post, attr):
            delattr(post, attr)


# メイン


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jp", required=True, help="長体化する和文 TTF")
    ap.add_argument("--latin", help="ラテンの移植元 Condensed TTF（省略可）")
    ap.add_argument(
        "--latin-italic",
        help="イタリックの移植元 Condensed Italic TTF。"
        "和文フォントはローマン体のファイルにイタリック字形を同梱していて "
        "ital フィーチャで切り替えるため、別ファイルとして渡す必要がある",
    )
    ap.add_argument(
        "--vmetrics",
        metavar="ASC,DESC,GAP",
        help="縦メトリクスを font units で指定して三組を揃え、"
        "USE_TYPO_METRICS を立てる。880,-212,0 で約 1.09em（混植前提の既定）、"
        "880,-120,0 でちょうど 1em。ルビ入りの行が高すぎるときはここで詰める",
    )
    ap.add_argument(
        "--tight-win-metrics",
        action="store_true",
        help="usWin* も --vmetrics に揃える。GDI 系でも行が詰まるが、"
        "はみ出す字形が切れることがある",
    )
    ap.add_argument(
        "--squeeze-leftovers",
        action="store_true",
        help="移植先が無いラテン（半角形、合字など）に、移植できたペアから"
        "実測した幅比を横方向にかける。既定では無効",
    )
    ap.add_argument("--params", help="params.json（省略時は既定値）")
    ap.add_argument(
        "--supplement",
        help="漢字を補う TTF（IBM Plex Sans SC など）。--jp に無い符号位置の"
        "漢字だけを足し、同じパラメータで長体化する。--jp にある字は触らない",
    )
    ap.add_argument("--family", default="Compl Sans JP Condensed",
                    help="出力ファミリー名。IBM と Plex は使用不可")
    ap.add_argument("--style", help="スタイル名。省略時は元フォントから引き継ぐ")
    ap.add_argument("--font-version", default="1.000",
                    help="バージョン。nameID 5 と head.fontRevision に入れる（例 1.000）")
    ap.add_argument("--vendor-id", default="CSJP",
                    help="OS/2 achVendID（4 文字）。元フォントの 'IBM ' を上書きする")
    ap.add_argument("--vendor-url", default="",
                    help="nameID 11（不具合報告先）。省略すると元フォントの URL が残る")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument(
        "--auto-stem",
        metavar="GLYPH",
        nargs="?",
        const=AUTO,
        help="縦画幅を実測して基準ステム幅にする。引数なしなら漢字を多数"
        "サンプリングして最頻値を取る（推奨）。文字やグリフ名を渡すと"
        "その 1 字の外接矩形を測る（素のたて棒でのみ有効）",
    )
    ap.add_argument(
        "--drop-gpos",
        action="store_true",
        help="GPOS を捨てる。移植ラテンにカーニングが効かなくなるが、"
        "元の字幅に基づくペア調整を無効にできる",
    )
    ap.add_argument(
        "--keep-glyph-names",
        action="store_true",
        help="post にグリフ名を残す。既定では落として 400KB ほど小さくする"
        "（レンダリングには使われない）",
    )
    ap.add_argument("-q", "--quiet", action="store_true",
                    help="1 ウェイトにつき 1 行だけ出す")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    low = args.family.lower()
    if "ibm" in low or "plex" in low:
        sys.exit(f"エラー: ファミリー名に 'IBM' / 'Plex' は使えません"
                 f"（OFL の予約フォント名）: {args.family!r}")

    R.reset()
    p = Params.from_json(args.params) if args.params else Params()

    jp = TTFont(args.jp)
    if "glyf" not in jp:
        sys.exit("エラー: TTF (glyf) 専用。Plex は TTF リリースを使ってください。")
    upem = jp["head"].unitsPerEm

    lat = None
    if args.latin:
        lat = TTFont(args.latin)
        if "glyf" not in lat:
            sys.exit("エラー: ラテン側も TTF が必要です。")
        if lat["head"].unitsPerEm != upem:
            sys.exit(f"エラー: upem 不一致 ({lat['head'].unitsPerEm} vs {upem})")

    _cm_all = jp.getBestCmap()
    kanji_names = {_cm_all[c] for c in _cm_all if 0x4E00 <= c <= 0x9FFF}

    cjk, latin_glyphs, jp_cmap = classify(
        jp, upem,
        donor_cmap=lat.getBestCmap() if lat else None,
        donor_names=frozenset(lat.getGlyphOrder()) if lat else frozenset(),
    )
    if args.auto_stem is not None:
        was = p.stem
        if args.auto_stem == AUTO:  # 引数なし: 漢字から統計的に測る
            cm = jp.getBestCmap()
            kanji = [cm[cp] for cp in sorted(cm) if 0x4E00 <= cp <= 0x9FFF]
            if not kanji:  # 漢字が無ければ和文グリフ全体から
                kanji = sorted(cjk)
            est, hist = measure_stem_auto(jp.getGlyphSet(), kanji, upem)
            how = f"mode of {min(len(kanji), 400)} kanji"
            if hist:
                top = " ".join(f"{v}:{c}" for v, c in hist.most_common(4))
                how += f", dist {top}"
        else:  # 参照グリフ 1 つの外接矩形
            ref = args.auto_stem
            cm = jp.getBestCmap()
            if len(ref) == 1 and ord(ref) in cm:
                ref = cm[ord(ref)]
            est = auto_stem(jp.getGlyphSet(), upem, ref=ref)
            how = f"from '{args.auto_stem}'"

        if est is None:
            R.warn(f"could not measure stem ({how}); keeping params value")
        else:
            p.stem = round(est, 5)
            R.row(f"stem     {p.stem * upem:.0f}u  x{p.stem_comp}   [{how}]")
            R.fact("stem", f"{p.stem * upem:.0f}u")
            if was and abs(was - p.stem) > 0.004:
                R.warn(f"overrode stem {was * upem:.0f}u from params.json"
                       f" with {p.stem * upem:.0f}u")

    added: list[str] = []
    if args.supplement:
        sup = TTFont(args.supplement)
        if "glyf" not in sup:
            sys.exit("エラー: --supplement も TTF (glyf) が必要です。")
        if sup["head"].unitsPerEm != upem:
            sys.exit(f"エラー: upem 不一致 ({sup['head'].unitsPerEm} vs {upem})")
        added = add_supplement(jp, sup)
        sup.close()
        cjk |= set(added)
        R.row(f"supplmt  {len(added)} han from {os.path.basename(args.supplement)}")
        R.fact("sup", str(len(added)))
        if added and not add_supported_language(jp, "zh-Hans"):
            R.warn("no meta table; slng not updated")

    originals = record_all(jp)
    hmtx = jp["hmtx"]

    # 和文を長体化
    adv_ratio = p.advance_ratio()
    if p.stem:
        amt = make_stem_map(p, upem, upem)
        mid = amt((p.center_x * upem, 0))
        edge = amt((0.0, 0.0))
        R.row(f"comp     +{mid:.1f}u mid / +{edge:.1f}u edge")
    sample_mins: list[float] = []
    for name in sorted(cjk):
        value = condense_outline(originals[name], p, upem, hmtx[name][0])
        write_glyph(jp, name, value, hmtx[name][0] * adv_ratio)
        if len(sample_mins) < 250 and name in kanji_names:
            pts = [q for _, q in (contour_to_struct(c) for c in split_contours(value))]
            gaps = counter_widths(pts, glyph_orientation(pts), upem)
            if gaps:
                sample_mins.append(min(gaps))

    if sample_mins:
        sample_mins.sort()
        p5 = sample_mins[len(sample_mins) // 20]
        mid = sample_mins[len(sample_mins) // 2]
        tight = sum(1 for m in sample_mins if m < upem * 0.025)
        R.row(f"counter  p5 {p5:.0f}u  median {mid:.0f}u"
              f"   {tight}/{len(sample_mins)} under {upem * 0.025:.0f}u")
        R.fact("ctr", f"p5 {p5:.0f}u")
        if p5 < upem * 0.015:
            R.warn(f"counters nearly touching (p5 {p5:.0f}u)"
                   f" -- try min_counter 0.03 in params.json")

    # ラテンを Condensed から移植
    replaced = 0
    attachments: list = []      # 移植する mark（立体とイタリックの両方）
    donor_classes: dict = {}    # 移植元の GDEF クラスを出力側の名前で
    added_latin: list[str] = []
    if lat is not None:
        lat_cmap = lat.getBestCmap()
        lat_orig = record_all(lat)
        lat_hmtx = lat["hmtx"]
        lat_names = set(lat.getGlyphOrder())
        lat_gdef = (lat["GDEF"].table.GlyphClassDef.classDefs
                    if "GDEF" in lat and lat["GDEF"].table.GlyphClassDef else {})
        pre_adv = {n: hmtx[n][0] for n in jp.getGlyphOrder()}  # 移植前の送り幅

        ital = None
        if args.latin_italic:
            ital = TTFont(args.latin_italic)
            if ital["head"].unitsPerEm != upem:
                sys.exit("エラー: イタリック側の upem が一致しません。")
            ital_cmap = ital.getBestCmap()
            ital_orig = record_all(ital)
            ital_hmtx = ital["hmtx"]
            ital_names = set(ital.getGlyphOrder())

        name_map: dict[str, list[str]] = {}
        ital_map: dict[str, list[str]] = {}
        ratios: list[float] = []

        def graft(target: str, lname: str, src_orig=None, src_hmtx=None) -> None:
            src_orig = lat_orig if src_orig is None else src_orig
            src_hmtx = lat_hmtx if src_hmtx is None else src_hmtx
            value = scale_outline(src_orig[lname], p.latin_scale)
            width = src_hmtx[lname][0] * p.latin_scale
            if hmtx[target][0]:
                ratios.append(width / hmtx[target][0])
            write_glyph(jp, target, value, width)

        done: set[str] = set()
        grafted_from: dict[str, str] = {}
        split: dict[int, str] = {}
        order = sorted(lat_cmap.items(), key=lambda kv: (kv[1] != jp_cmap.get(kv[0]), kv[0]))
        for cp, lname in order:
            if is_cjk(cp) or cp not in jp_cmap:
                continue
            target = jp_cmap[cp]
            if target in cjk:
                continue
            if target in done:
                prev = grafted_from[target]
                if prev != lname and (lat_hmtx[prev][0] != lat_hmtx[lname][0]
                                      or lat_gdef.get(prev) != lat_gdef.get(lname)):
                    split[cp] = lname
                continue
            graft(target, lname)
            done.add(target)
            grafted_from[target] = lname
            name_map.setdefault(lname, []).append(target)
            replaced += 1

        by_name = 0
        for target in sorted(latin_glyphs - done - cjk):
            if target in lat_names and target in lat_orig:
                graft(target, target)
                done.add(target)
                name_map.setdefault(target, []).append(target)
                by_name += 1
        replaced += by_name

        by_ital = 0
        if ital is not None:
            for target in jp.getGlyphOrder():
                if target in cjk or target in done or not target.endswith(".italic"):
                    continue
                src = target[: -len(".italic")]
                if src in ital_names:
                    graft(target, src, ital_orig, ital_hmtx)
                    done.add(target)
                    ital_map.setdefault(src, []).append(target)
                    by_ital += 1
        replaced += by_ital

        have = jp.getBestCmap()
        new_cps = {cp: ln for cp, ln in lat_cmap.items()
                   if cp not in have and not is_cjk(cp) and not is_pua(cp)}
        new_cps.update(split)
        app = GlyphAppender(jp, ".lat")
        by_donor: dict[str, str] = {}
        ital_by_donor: dict[str, str] = {}
        ital_subst: dict[str, str] = {}
        cmap_add: dict[int, str] = {}
        for cp, lname in sorted(new_cps.items()):
            if lname not in by_donor:
                by_donor[lname] = app.add(
                    lname, scale_outline(lat_orig[lname], p.latin_scale),
                    lat_hmtx[lname][0] * p.latin_scale)
                name_map.setdefault(lname, []).append(by_donor[lname])
            up = by_donor[lname]
            cmap_add[cp] = up
            iname = ital_cmap.get(cp) if ital is not None else None
            if iname and up not in ital_subst:
                if iname not in ital_by_donor:
                    ital_by_donor[iname] = app.add(
                        f"{up}.italic", scale_outline(ital_orig[iname], p.latin_scale),
                        ital_hmtx[iname][0] * p.latin_scale)
                    ital_map.setdefault(iname, []).append(ital_by_donor[iname])
                ital_subst[up] = ital_by_donor[iname]

        sharing: dict[str, list[int]] = {}
        for cp, g in have.items():
            if cp not in split:
                sharing.setdefault(g, []).append(cp)
        cur_gs = jp.getGlyphSet()
        separated = 0
        for g, cps_g in sorted(sharing.items()):
            marks_g = [c for c in cps_g if is_combining(c)]
            chars_g = [c for c in cps_g if not is_combining(c)]
            if not marks_g or not chars_g:
                continue
            if hmtx[g][0] > 0:
                copy = app.add(f"{g}.mark", decomposed(cur_gs, g), hmtx[g][0])
                cmap_add.update({c: copy for c in marks_g})
            elif pre_adv[g] > 0:
                value = condense_outline(originals[g], p, upem, pre_adv[g])
                char = app.add(f"{g}.char", value, pre_adv[g] * adv_ratio)
                cmap_add.update({c: char for c in chars_g})
            else:
                continue
            separated += 1
        added_latin = app.commit()
        map_codepoints(jp, cmap_add)
        done |= set(added_latin)
        if ital_subst and not add_single_subst(jp, "ital", ital_subst):
            R.warn("no single-substitution 'ital' lookup; added italics are unreachable")

        R.row(f"graft    {replaced} latin (cmap {replaced - by_name - by_ital}"
              f" byname {by_name} italic {by_ital})"
              f"   added {len(by_donor)} + italic {len(ital_by_donor)}"
              f" (split {len(split)}, mark/char {separated})")
        R.fact("graft", f"{replaced}+{len(added_latin)}")

        attachments = extract_mark_attachments(lat, name_map, p.latin_scale)
        donor_classes = donor_glyph_classes(lat, name_map)
        if ital is not None:
            attachments += extract_mark_attachments(ital, ital_map, p.latin_scale)
            donor_classes.update(donor_glyph_classes(ital, ital_map))
            ital.close()

        if args.squeeze_leftovers and ratios:
            ratio = sum(ratios) / len(ratios)
            n = 0
            for name in jp.getGlyphOrder():
                if name in cjk or name in done or name == ".notdef":
                    continue
                if not hmtx[name][0]:
                    continue
                write_glyph(jp, name, scale_outline(originals[name], ratio, 1.0),
                            hmtx[name][0] * ratio)
                n += 1
            R.row(f"squeeze  {n} leftover glyphs x{ratio:.3f}")
        lat.close()

    # 残りのグリフもデコンポーズ済みで書き戻す
    for name in jp.getGlyphOrder():
        if name in cjk:
            continue
        if jp["glyf"][name].isComposite():
            write_glyph(jp, name, originals[name], hmtx[name][0])

    # メタデータ
    jp_name = jp["name"]
    style = (args.style or jp_name.getDebugName(17)
             or jp_name.getDebugName(2) or "Regular")
    note = (
        f"CJK outlines condensed from {os.path.basename(args.jp)}; "
        f"Latin outlines from {os.path.basename(args.latin) if args.latin else 'n/a'}. "
        "Not affiliated with or endorsed by the original vendor."
    )
    set_names(jp, args.family, style, note, args.font_version)
    set_width_class(jp, p.width * p.face)
    set_font_version(jp, args.font_version)
    set_vendor(jp, args.vendor_id, args.vendor_url)

    before = vmetrics_of(jp, upem)
    if args.vmetrics:
        try:
            asc, desc, gap = (int(v) for v in args.vmetrics.split(","))
        except ValueError:
            sys.exit("エラー: --vmetrics は ASC,DESC,GAP の形式（例 880,-212,0）")
        lo, hi, lo_ch, hi_ch = ref_extent(jp, _REF_LOW + _REF_HIGH)
        set_vmetrics(jp, asc, desc, gap, args.tight_win_metrics)
        after = vmetrics_of(jp, upem)
        R.row(f"vmetric  {before[0]:.3f} -> {after[0]:.3f}em"
              f"   win {after[2]:.3f}em   USE_TYPO"
              f" {'on' if after[3] else 'off'}")
        R.fact("line", f"{after[0]:.3f}em")
        need = hi - lo
        if need > asc - desc + gap:
            over = []
            if hi > asc:
                over.append(f"'{hi_ch}' +{hi - asc}u above")
            if lo < desc:
                over.append(f"'{lo_ch}' {lo - desc}u below")
            R.warn(f"glyphs need {need / upem:.3f}em ({', '.join(over)});"
                   f" lines may overlap at line-height:normal."
                   f" use {hi},{lo},0 to avoid")
    else:
        R.row(f"vmetric  {before[0]:.3f}em   win {before[2]:.3f}em"
              f"   USE_TYPO {'on' if before[3] else 'off'}")
        if not before[3]:
            R.warn("USE_TYPO_METRICS is off -- line height varies by platform")

    if args.drop_gpos and "GPOS" in jp:
        del jp["GPOS"]
    else:
        scaled = scale_prop_metrics(jp, adv_ratio)
        if scaled:
            R.row(f"palt     {scaled} values x{adv_ratio}")

    if attachments:
        if "GPOS" not in jp:
            R.warn("--drop-gpos: mark positioning not added")
        else:
            n_lookups, n_marks, n_bases = add_mark_feature(jp, attachments)
            build_glyph_classes(jp, donor_classes)
            R.row(f"mark     {n_lookups} lookups, {n_marks} marks on {n_bases} bases"
                  f" (+GDEF)")

    # サイズ
    shared = share_duplicate_outlines(jp)
    if not args.keep_glyph_names:
        drop_glyph_names(jp)
    R.row(f"size     {shared} duplicate outlines shared"
          f"   glyph names {'kept' if args.keep_glyph_names else 'dropped (post v3)'}")

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    jp.save(args.out)
    R.fact("MB", f"{os.path.getsize(args.out) / 1e6:.2f}")
    R.render("quiet" if args.quiet else "full", args.out, args.verbose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
