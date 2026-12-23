"""合成フォントを使ったビルドテスト。"""
import os
import sys

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def rect(pen, x0, y0, x1, y1):
    pen.moveTo((x0, y0)); pen.lineTo((x1, y0))
    pen.lineTo((x1, y1)); pen.lineTo((x0, y1)); pen.closePath()


def rect_r(pen, x0, y0, x1, y1):
    pen.moveTo((x0, y0)); pen.lineTo((x0, y1))
    pen.lineTo((x1, y1)); pen.lineTo((x1, y0)); pen.closePath()


def kanji_kuchi(pen):
    rect(pen, 120, 80, 880, 860)
    rect_r(pen, 220, 180, 780, 760)


def bar_I(pen):
    rect(pen, 80, 0, 120, 700)


def letter_H(pen, stem=40, w=500):
    rect(pen, 60, 0, 60 + stem, 700)
    rect(pen, w - stem - 60, 0, w - 60, 700)
    rect(pen, 60 + stem, 330, w - stem - 60, 370)


def kanji_nichi(pen):  # 日っぽいもの: 縦2本 + 横3本
    rect(pen, 200, 60, 250, 880)
    rect(pen, 750, 60, 800, 880)
    rect(pen, 200, 830, 800, 880)
    rect(pen, 200, 440, 800, 490)
    rect(pen, 200, 60, 800, 110)


def curve_glyph(pen):  # 曲線と全オフカーブ輪郭の経路も通す
    pen.moveTo((200, 100)); pen.qCurveTo((500, 900), (800, 100))
    pen.lineTo((700, 100)); pen.qCurveTo((500, 600), (300, 100)); pen.closePath()
    pen.qCurveTo((400, 500), (500, 620), (600, 500), (500, 380), None)
    pen.closePath()


def build(path, latin_stem, latin_w, with_cjk):
    order = [".notdef", "space", "I", "H", "Aacute"]
    cmap = {0x20: "space", 0x49: "I", 0x48: "H", 0xC1: "Aacute"}
    widths = {".notdef": 500, "space": 250, "I": 200,
              "H": latin_w, "Aacute": latin_w}
    glyphs = {}
    for name, fn in ((".notdef", None), ("space", None), ("I", bar_I)):
        pen = TTGlyphPen(None)
        if fn:
            fn(pen)
        glyphs[name] = pen.glyph()
    pen = TTGlyphPen(None); letter_H(pen, latin_stem, latin_w); glyphs["H"] = pen.glyph()
    pen = TTGlyphPen(glyphs); pen.addComponent("H", (1, 0, 0, 1, 0, 0))
    glyphs["Aacute"] = pen.glyph()
    order.append("H.alt"); widths["H.alt"] = latin_w
    pen = TTGlyphPen(None); letter_H(pen, latin_stem, latin_w)
    glyphs["H.alt"] = pen.glyph()
    if with_cjk:  # 和文フォントはローマン体の中にイタリックを同梱している
        order.append("H.italic"); widths["H.italic"] = latin_w
        pen = TTGlyphPen(None); letter_H(pen, latin_stem, latin_w)
        glyphs["H.italic"] = pen.glyph()

    if with_cjk:
        for name, cp, fn in (("uni65E5", 0x65E5, kanji_nichi), ("uni3042", 0x3042, curve_glyph),
                             ("uni4E28", 0x4E28, lambda pn: rect(pn, 475, 60, 525, 880)),
                             ("uni53E3", 0x53E3, kanji_kuchi)):
            order.append(name); cmap[cp] = name; widths[name] = 1000
            pen = TTGlyphPen(None); fn(pen); glyphs[name] = pen.glyph()
        order.append("uni65E5.vert"); widths["uni65E5.vert"] = 1000
        pen = TTGlyphPen(None); kanji_nichi(pen); glyphs["uni65E5.vert"] = pen.glyph()
        order.append("uni3042.pwid"); widths["uni3042.pwid"] = 600
        pen = TTGlyphPen(None); curve_glyph(pen); glyphs["uni3042.pwid"] = pen.glyph()
        order.append("uniFF28"); cmap[0xFF28] = "uniFF28"; widths["uniFF28"] = 1000
        pen = TTGlyphPen(None); letter_H(pen, 60, 1000); glyphs["uniFF28"] = pen.glyph()
        order.append("uni2460"); cmap[0x2460] = "uni2460"; widths["uni2460"] = 1000
        pen = TTGlyphPen(None); kanji_kuchi(pen); glyphs["uni2460"] = pen.glyph()
        order.append("uniFF28.pwid"); widths["uniFF28.pwid"] = 700
        pen = TTGlyphPen(None); letter_H(pen, 60, 700); glyphs["uniFF28.pwid"] = pen.glyph()

    metrics = {}
    for name, g in glyphs.items():
        xs = [x for x, y in getattr(g, "coordinates", [])]
        metrics[name] = (widths[name], min(xs) if xs else 0)

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=880, descent=-212)
    fb.setupNameTable({"familyName": "Test", "styleName": "Regular",
                       "psName": "Test-Regular", "copyright": "(c) test"})
    fb.setupOS2(sTypoAscender=880, sTypoDescender=-212)
    fb.setupPost()
    if with_cjk:
        fb.addOpenTypeFeatures(
            "feature pwid { sub uni3042 by uni3042.pwid;"
            " sub uniFF28 by uniFF28.pwid; } pwid;\n"
            "feature fwid { sub H by uniFF28; } fwid;\n"
            "feature salt { sub H by H.alt; } salt;\n"
            "feature ital { sub H by H.italic; } ital;\n"
            "feature hwid { sub uniFF28 by H; } hwid;\n"
            "feature palt { pos uni53E3 <-40 0 -100 0>; } palt;\n"
        )
    fb.save(path)


def check_style_inherit(jp, lat):
    """--style 省略時に nameID 17 を優先すること。"""
    import build as builder

    src = os.path.join(HERE, "_split.ttf")
    f = TTFont(jp)
    n = f["name"]
    n.setName("Test SemiBold", 1, 3, 1, 0x409)
    n.setName("Regular", 2, 3, 1, 0x409)
    n.setName("Test", 16, 3, 1, 0x409)
    n.setName("SemiBold", 17, 3, 1, 0x409)
    f.save(src)

    out = os.path.join(HERE, "_inherit.ttf")
    builder.main(["--jp", src, "--latin", lat, "--family", "Foo", "-o", out])
    got = TTFont(out)["name"]
    assert got.getDebugName(17) == "SemiBold", \
        f"nameID 2 を見てしまっている: [1]{got.getDebugName(1)} [2]{got.getDebugName(2)}"
    assert got.getDebugName(1) == "Foo SemiBold", got.getDebugName(1)


def check_naming(jp, lat, ital):
    """RIBBI 外のウェイトはレガシーのファミリー名が分かれること。"""
    import build as builder

    out = os.path.join(HERE, "_semibold.ttf")
    builder.main(["--jp", jp, "--latin", lat, "--latin-italic", ital,
                  "--family", "Test JP Condensed", "--style", "SemiBold",
                  "-o", out])
    n = TTFont(out)["name"]
    assert n.getDebugName(1) == "Test JP Condensed SemiBold", n.getDebugName(1)
    assert n.getDebugName(2) == "Regular", n.getDebugName(2)
    assert n.getDebugName(16) == "Test JP Condensed", n.getDebugName(16)
    assert n.getDebugName(17) == "SemiBold", n.getDebugName(17)
    assert n.getDebugName(6) == "TestJPCondensed-SemiBold", n.getDebugName(6)

    out2 = os.path.join(HERE, "_bolditalic.ttf")
    builder.main(["--jp", jp, "--latin", lat, "--family", "Test JP Condensed",
                  "--style", "Bold Italic", "-o", out2])
    g = TTFont(out2)
    n2, os2 = g["name"], g["OS/2"]
    assert n2.getDebugName(1) == "Test JP Condensed", n2.getDebugName(1)
    assert n2.getDebugName(2) == "Bold Italic", n2.getDebugName(2)
    assert n2.getDebugName(16) is None, "RIBBI なら 16/17 は入れない"
    assert os2.fsSelection & (1 << 0) and os2.fsSelection & (1 << 5)
    assert g["head"].macStyle & 0b11 == 0b11, "macStyle が合っていない"


def check_stem_measurement(jp_path):
    """統計測定が設計上のステム幅を当てること。"""
    from condense import auto_stem, measure_stem_auto

    f = TTFont(jp_path)
    gs = f.getGlyphSet()
    cm = f.getBestCmap()
    kanji = [cm[cp] for cp in sorted(cm) if 0x4E00 <= cp <= 0x9FFF]
    est, hist = measure_stem_auto(gs, kanji, 1000)
    assert est is not None and round(est * 1000) == 50, f"統計測定が外れた: {hist}"
    latin_ref = auto_stem(gs, 1000, ref="I")
    print(f"ステム幅: 統計 {est * 1000:.0f} / ラテン 'I' 基準 {latin_ref * 1000:.0f}")


def check_min_counter():
    """min_counter が白を守り、余裕があるときは何もしないこと。"""
    from fontTools.pens.recordingPen import RecordingPen
    from condense import (Params, condense_outline, counter_widths,
                          contour_to_struct, split_contours, glyph_orientation)

    def gaps(v):
        pts = [q for _, q in (contour_to_struct(c) for c in split_contours(v))]
        return counter_widths(pts, glyph_orientation(pts), 1000)

    pen = RecordingPen()          # 縦画 3 本、白 60 units しかない
    for x in (150, 400, 650):
        rect(pen, x, 100, x + 190, 880)

    def run(mc):
        p = Params(width=0.8, counter_x=0.12, stem=0.12, stem_comp=1.0,
                   min_counter=mc)
        return min(gaps(condense_outline(pen.value, p, 1000, 1000)))

    off, on = run(0.0), run(0.03)
    assert off < 15, f"前提が崩れている（白が最初から広い）: {off}"
    assert 29 <= on <= 31, f"白が守れていない: {on}"

    wide = RecordingPen()
    for x in (100, 600):
        rect(wide, x, 100, x + 100, 880)
    p0 = Params(width=0.8, counter_x=0.12, stem=0.12, stem_comp=1.0)
    p1 = Params(width=0.8, counter_x=0.12, stem=0.12, stem_comp=1.0,
                min_counter=0.03)
    a = condense_outline(wide.value, p0, 1000, 1000)
    b = condense_outline(wide.value, p1, 1000, 1000)
    assert a == b, "白に余裕があるのに補正が弱められている"
    print(f"min_counter: 白 {off:.0f} -> {on:.0f} units（余裕がある字は不変）")


def check_supplement():
    """--supplement が、和文に無い漢字だけを足すこと。"""
    import build as builder
    from fontTools.ttLib import newTable

    def two_stems(pen):
        rect(pen, 200, 60, 280, 880)
        rect(pen, 700, 60, 780, 880)

    def make(path, glyph_fns, cmap, with_meta):
        order = [".notdef", "space"] + [n for n, _ in glyph_fns]
        glyphs = {".notdef": TTGlyphPen(None).glyph(), "space": TTGlyphPen(None).glyph()}
        for n, fn in glyph_fns:
            pen = TTGlyphPen(None); fn(pen); glyphs[n] = pen.glyph()
        hm, vm = {}, {}
        for n, g in glyphs.items():
            xs = [x for x, y in getattr(g, "coordinates", [])]
            ys = [y for x, y in getattr(g, "coordinates", [])]
            hm[n] = (250 if n == "space" else 1000, min(xs) if xs else 0)
            vm[n] = (1000, 880 - max(ys) if ys else 0)
        fb = FontBuilder(1000, isTTF=True)
        fb.setupGlyphOrder(order)
        fb.setupCharacterMap({0x20: "space", **cmap})
        fb.setupGlyf(glyphs)
        fb.setupHorizontalMetrics(hm)
        fb.setupHorizontalHeader(ascent=880, descent=-120)
        fb.setupVerticalMetrics(vm)
        fb.setupVerticalHeader(ascent=500, descent=-500)
        fb.setupNameTable({"familyName": "Test", "styleName": "Regular",
                           "psName": "Test-Regular", "copyright": "(c) test"})
        fb.setupOS2(sTypoAscender=880, sTypoDescender=-120)
        fb.setupPost()
        if with_meta:
            meta = newTable("meta"); meta.data = {"dlng": "ja"}
            fb.font["meta"] = meta
        fb.save(path)

    jp = os.path.join(HERE, "_sup_jp.ttf")
    sc = os.path.join(HERE, "_sup_sc.ttf")
    out = os.path.join(HERE, "_sup_out.ttf")
    make(jp, [("uni65E5", kanji_nichi),
              ("uni4E28", lambda pn: rect(pn, 475, 60, 525, 880)),
              ("uni53E3", kanji_kuchi),
              ("uni4EEC", kanji_kuchi)],  # cmap に載らない同名グリフ
         {0x65E5: "uni65E5", 0x4E28: "uni4E28", 0x53E3: "uni53E3"}, True)
    sc_only = {0x4E2A: "a", 0x4EEC: "b", 0x8FD9: "c", 0x8BF4: "d", 0x20000: "e"}
    make(sc, [("sc_ri", lambda pn: rect(pn, 100, 100, 900, 800)),  # 日 だが別字形
              *((n, two_stems) for n in sc_only.values()),
              ("pua", two_stems), ("bopo", two_stems)],
         {0x65E5: "sc_ri", **{cp: n for cp, n in sc_only.items()},
          0xE800: "pua", 0x3105: "bopo"}, False)

    builder.main(["--jp", jp, "--supplement", sc, "--auto-stem",
                  "--family", "Test Sup", "--keep-glyph-names", "-o", out, "-q"])
    assert builder.R.facts["stem"] == "50u", \
        f"補完元の字で縦画幅を測っている: {builder.R.facts['stem']}"

    f = TTFont(out)
    cm = f.getBestCmap()
    for cp in sc_only:
        assert cp in cm, f"U+{cp:04X} が足されていない"
    assert 0xE800 not in cm, "私用領域を足している"
    assert 0x3105 not in cm, "漢字以外（注音）を足している"
    assert f["glyf"][cm[0x65E5]].numberOfContours == 5, "両方にある字が補完元に置き換わった"
    assert cm[0x4EEC] != "uni4EEC" and "uni4EEC" in f.getGlyphOrder(), \
        f"同名グリフとぶつかっている: {cm[0x4EEC]}"
    for t in f["cmap"].tables:
        if t.format == 4:
            assert all(cp <= 0xFFFF for cp in t.cmap), "format 4 に BMP 外が入った"
    assert any(t.format == 12 and 0x20000 in t.cmap for t in f["cmap"].tables), \
        "拡張 B が format 12 に入っていない"
    for cp in sc_only:
        name = cm[cp]
        assert name in f["vmtx"].metrics, f"{name} の vmtx が無い"
        assert f["hmtx"][name][0] == round(1000 * 0.86), f"{name} が長体化されていない"
    assert f["meta"].data == {"dlng": "ja", "slng": "ja, zh-Hans"}, f["meta"].data
    print(f"補完: 漢字 {len(sc_only)} 字を追加（私用領域・注音は除外、縦画幅 50 のまま）")


def check_latin_additions():
    """ベトナム語など、和文フォントに無いラテンを移植元から足すこと。"""
    import build as builder

    def make(path, glyphs, cmap, adv, fea, vertical):
        order = [".notdef"] + [n for n in glyphs]
        built = {".notdef": TTGlyphPen(None).glyph()}
        for n, box in glyphs.items():
            pen = TTGlyphPen(None)
            if box:
                rect(pen, *box)
            built[n] = pen.glyph()
        hm = {}
        for n, g in built.items():
            xs = [x for x, y in getattr(g, "coordinates", [])]
            hm[n] = (adv.get(n, 500), min(xs) if xs else 0)
        fb = FontBuilder(1000, isTTF=True)
        fb.setupGlyphOrder(order)
        fb.setupCharacterMap(cmap)
        fb.setupGlyf(built)
        fb.setupHorizontalMetrics(hm)
        fb.setupHorizontalHeader(ascent=880, descent=-120)
        if vertical:
            fb.setupVerticalMetrics({n: (1000, 0) for n in order})
            fb.setupVerticalHeader(ascent=500, descent=-500)
        fb.setupNameTable({"familyName": "Test", "styleName": "Regular",
                           "psName": "Test-Regular", "copyright": "(c) test"})
        fb.setupOS2(sTypoAscender=880, sTypoDescender=-120)
        fb.setupPost()
        fb.addOpenTypeFeatures(fea)
        fb.save(path)

    jp = os.path.join(HERE, "_vi_jp.ttf")
    lat = os.path.join(HERE, "_vi_lat.ttf")
    ital = os.path.join(HERE, "_vi_ital.ttf")
    out = os.path.join(HERE, "_vi_out.ttf")

    make(jp, {"space": None, "o": (100, 0, 500, 500),
              "grave": (200, 600, 300, 700), "uni0302": (250, 600, 350, 700),
              "o.italic": (120, 0, 520, 500), "grave.italic": (220, 600, 320, 700),
              "uni0302.italic": (270, 600, 370, 700), "uni4E00": (100, 100, 900, 900),
              "underscore": (50, -120, 450, -60), "acutecomb": (250, 600, 380, 720),
              "uniFF3F": (0, -120, 1000, -60), "acute.full": (400, 600, 600, 720),
              "acutecomb.rotat": (600, 250, 720, 380), "acute.half": (200, 600, 300, 720),
              "fi": (50, 0, 450, 700)},
         {0x20: "space", 0x6F: "o", 0x60: "grave", 0x300: "grave",
          0x2C6: "uni0302", 0x302: "uni0302", 0x4E00: "uni4E00",
          0x5F: "underscore", 0x332: "underscore", 0x301: "acutecomb",
          0x2CA: "acutecomb", 0xFF3F: "uniFF3F", 0xB4: "acute.full", 0xFB01: "fi"},
         {"space": 250, "o": 600, "grave": 630, "uni0302": 630, "o.italic": 600,
          "grave.italic": 630, "uni0302.italic": 630, "uni4E00": 1000,
          "underscore": 508, "acutecomb": 630, "uniFF3F": 1000, "acute.full": 1000,
          "acutecomb.rotat": 1000, "acute.half": 500, "fi": 600},
         "feature ital { sub o by o.italic; sub grave by grave.italic;"
         " sub uni0302 by uni0302.italic; } ital;\n"
         "feature fwid { sub underscore by uniFF3F; sub acutecomb by acute.full; } fwid;\n"
         "feature hwid { sub acutecomb by acute.half; sub acute.full by acute.half; } hwid;\n"
         "feature vrt2 { sub acutecomb by acutecomb.rotat; } vrt2;\n"
         "feature palt { pos uni4E00 <-10 0 -20 0>; } palt;\n", True)
    assert "GDEF" not in TTFont(jp), "前提が崩れている（和文側に GDEF がある）"

    def donor(path, base_x, adv_o):
        glyphs = {"space": None, "o": (100, 0, 400, 500), "ohorn": (100, 0, 460, 560),
                  "uni1EE3": (100, -80, 460, 560), "grave": (100, 600, 200, 700),
                  "circumflex": (100, 600, 220, 700), "uni0300": (-200, 600, -100, 700),
                  "uni0302": (-210, 600, -90, 700), "uni0323": (-170, -80, -130, -40),
                  "uni0301": (-180, 600, -120, 720), "underscore": (0, -120, 500, -60),
                  "fi": (40, 0, 420, 700), "pua": (0, 0, 100, 100)}
        cmap = {0x20: "space", 0x6F: "o", 0x1A1: "ohorn", 0x1EE3: "uni1EE3",
                0x60: "grave", 0x2C6: "circumflex", 0x300: "uni0300",
                0x302: "uni0302", 0x323: "uni0323", 0x301: "uni0301",
                0x5F: "underscore", 0xFB01: "fi", 0xE000: "pua"}
        adv = {"space": 212, "o": adv_o, "ohorn": adv_o + 60, "uni1EE3": adv_o + 60,
               "grave": 300, "circumflex": 300, "uni0300": 0, "uni0302": 0, "uni0323": 0,
               "uni0301": 0, "underscore": 500}
        fea = ("markClass [uni0300 uni0302 uni0301] <anchor -150 600> @TOP;\n"
               "markClass uni0323 <anchor -150 -20> @BOTTOM;\n"
               "feature mark { pos base [o ohorn] <anchor %d 520> mark @TOP"
               " <anchor %d 0> mark @BOTTOM; } mark;\n"
               "table GDEF { GlyphClassDef [o ohorn uni1EE3 grave circumflex underscore],"
               " [fi], [uni0300 uni0302 uni0323 uni0301], ; } GDEF;\n" % (base_x, base_x))
        make(path, glyphs, cmap, adv, fea, False)

    donor(lat, 250, 500)
    donor(ital, 270, 480)

    builder.main(["--jp", jp, "--latin", lat, "--latin-italic", ital,
                  "--family", "Test Viet", "--keep-glyph-names", "-o", out, "-q"])
    f = TTFont(out)
    cm, hm = f.getBestCmap(), f["hmtx"]

    for cp in (0x1A1, 0x1EE3, 0x323):
        assert cp in cm, f"U+{cp:04X} が足されていない"
        assert cm[cp] in f["vmtx"].metrics, f"{cm[cp]} の vmtx が無い"
    assert 0xE000 not in cm, "私用領域を足している"
    assert hm[cm[0x1A1]][0] == 560 and hm[cm[0x323]][0] == 0

    assert cm[0x300] != cm[0x60] and hm[cm[0x300]][0] == 0 and hm[cm[0x60]][0] == 300, \
        "U+0300 と ` が分かれていない"
    assert cm[0x302] == "uni0302" and hm["uni0302"][0] == 0, \
        "名前が一致する U+0302 が元のグリフを使っていない"
    assert cm[0x2C6] != "uni0302" and hm[cm[0x2C6]][0] == 300

    ital_map = {}
    for lk in f["GSUB"].table.LookupList.Lookup:
        for st in lk.SubTable:
            ital_map.update(getattr(st, "mapping", {}) or {})
    for cp in (0x1A1, 0x323, 0x300):
        assert cm[cp] in ital_map, f"{cm[cp]} が ital に登録されていない"
    assert hm[ital_map[cm[0x1A1]]][0] == 540, "イタリックが Italic 側から作られていない"

    gpos = f["GPOS"].table
    tags = [r.FeatureTag for r in gpos.FeatureList.FeatureRecord]
    assert "mark" in tags and "palt" in tags and tags == sorted(tags), tags
    mark_i = tags.index("mark")
    for s in gpos.ScriptList.ScriptRecord:
        assert mark_i in s.Script.DefaultLangSys.FeatureIndex, f"{s.ScriptTag} から mark が見えない"
    bases, marks = {}, {}
    for li in gpos.FeatureList.FeatureRecord[mark_i].Feature.LookupListIndex:
        for st in gpos.LookupList.Lookup[li].SubTable:
            for g, r in zip(st.BaseCoverage.glyphs, st.BaseArray.BaseRecord):
                bases.setdefault(g, []).extend(
                    (a.XCoordinate, a.YCoordinate) for a in r.BaseAnchor if a)
            for g, r in zip(st.MarkCoverage.glyphs, st.MarkArray.MarkRecord):
                marks[g] = (r.MarkAnchor.XCoordinate, r.MarkAnchor.YCoordinate)
    assert (250, 520) in bases["o"] and (250, 0) in bases[cm[0x1A1]], bases
    assert (270, 520) in bases["o.italic"], "イタリック側の mark が入っていない"
    assert marks[cm[0x323]] == (-150, -20) and cm[0x300] in marks and "uni0302.italic" in marks

    classes = f["GDEF"].table.GlyphClassDef.classDefs
    for g in (cm[0x300], "uni0302", cm[0x323], "uni0302.italic", ital_map[cm[0x323]]):
        assert classes.get(g) == 3, f"{g} が結合記号クラスでない: {classes.get(g)}"
    for g in ("o", "uni4E00", cm[0x60], cm[0x1A1]):
        assert classes.get(g) == 1, f"{g} が基底字クラスでない: {classes.get(g)}"

    assert cm[0x332] != cm[0x5F], "_ と U+0332 が分かれていない"
    assert classes[cm[0x5F]] == 1 and classes[cm[0x332]] == 3, \
        (classes[cm[0x5F]], classes[cm[0x332]])
    assert hm[cm[0x332]][0] == hm[cm[0x5F]][0] == 500, "U+0332 の複製が _ と同じでない"
    assert cm[0x2CA] != cm[0x301] and hm[cm[0x301]][0] == 0 and classes[cm[0x301]] == 3
    assert hm[cm[0x2CA]][0] == round(630 * 0.86) and classes[cm[0x2CA]] == 1, \
        "ˊ が幅のある字として残っていない"
    for cp in (0xFF3F, 0xB4):  # fwid で結合記号からつながる全角の字は基底字のまま
        assert classes[cm[cp]] == 1, f"U+{cp:04X} が結合記号になっている"
    assert classes["acutecomb.rotat"] == 3, "結合記号の縦組み用の異形が基底字になっている"
    assert classes["acute.half"] == 1, "´ からも来る acute.half が結合記号になっている"
    assert classes[cm[0xFB01]] == 2, "移植元の合字クラスが消えている"

    out2 = os.path.join(HERE, "_vi_out2.ttf")
    builder.main(["--jp", jp, "--latin", lat, "--latin-italic", ital,
                  "--family", "Test Viet", "-o", out2, "-q"])
    f2 = TTFont(out2)
    assert f2["post"].formatType == 3.0, "グリフ名が落ちていない"
    assert f2.getBestCmap().keys() == cm.keys()
    print("ラテン追加: ơ ợ ̣ を追加、共有アクセントを分離、ital・mark・GDEF も移植")


def check_holes(jp_path):
    """ホールを持つグリフで法線が裏返っていないこと。"""
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from condense import Params, condense_outline

    gs = TTFont(jp_path).getGlyphSet()
    pen = DecomposingRecordingPen(gs); gs["uni53E3"].draw(pen)

    def edges(stem, comp):
        p = Params(width=0.84, counter_x=0.0, stem=stem, stem_comp=comp)
        out = condense_outline(pen.value, p, 1000, 1000)
        return sorted({round(a[0], 1) for op, args in out for a in args if a})

    naive = edges(0.0, 0.0)          # 補正なし
    fixed = edges(0.04, 1.0)         # 補正あり

    assert len(naive) == 4 and len(fixed) == 4, f"角が面取りされている: {fixed}"
    n_left, n_hole = naive[1] - naive[0], naive[2] - naive[1]
    f_left, f_hole = fixed[1] - fixed[0], fixed[2] - fixed[1]

    assert f_left > n_left, f"枠が太っていない: {n_left} -> {f_left}"
    assert f_hole < n_hole, f"ホールが広がっている（法線が裏返り）: {n_hole} -> {f_hole}"
    assert abs((fixed[3] - fixed[0]) - (naive[3] - naive[0]) - 6.4) < 0.5, "外郭の広がりが想定外"
    print(f"口: 枠 {n_left:.1f} -> {f_left:.1f} / カウンター {n_hole:.1f} -> {f_hole:.1f}")


def main():
    jp, lat, out = (os.path.join(HERE, n) for n in
                    ("_jp.ttf", "_latin.ttf", "_out.ttf"))
    build(jp, latin_stem=40, latin_w=500, with_cjk=True)
    build(lat, latin_stem=44, latin_w=400, with_cjk=False)
    ital = os.path.join(HERE, "_italic.ttf")
    build(ital, latin_stem=46, latin_w=360, with_cjk=False)

    import build as builder
    import demo as demogen
    from condense import Params

    Params(width=0.84, counter_x=0.15, stem=0.0).to_json(os.path.join(HERE, "_p.json"))
    check_stem_measurement(jp)
    builder.main(["--jp", jp, "--latin", lat, "--latin-italic", ital,
                  "--params", os.path.join(HERE, "_p.json"),
                  "--family", "Test JP Condensed", "--auto-stem",
                  "--vmetrics", "880,-212,0", "--keep-glyph-names", "-o", out])

    f = TTFont(out)
    jp_path_for_check = jp
    glyf, hmtx = f["glyf"], f["hmtx"]

    assert hmtx["uni65E5"][0] == round(1000 * 0.84), hmtx["uni65E5"]
    assert hmtx["uni65E5.vert"][0] == round(1000 * 0.84), "cmap 外の全角も対象"

    def stem_of(font, name):
        g = font["glyf"][name]
        return g.xMax - g.xMin

    src = stem_of(TTFont(jp), "uni4E28")
    got = stem_of(f, "uni4E28")

    from condense import Params as _P, condense_outline as _c
    from fontTools.pens.recordingPen import DecomposingRecordingPen as _DRP
    src_font = TTFont(jp); gs = src_font.getGlyphSet()
    pen = _DRP(gs); gs["uni4E28"].draw(pen)
    naive = _c(pen.value, _P(width=0.84, counter_x=0.15, stem=0.0), 1000)
    nxs = [a[0] for op, args in naive for a in args if a]
    naive_stem = round(max(nxs) - min(nxs))

    assert naive_stem < got, f"補正が効いていない: 補正なし {naive_stem} / あり {got}"
    assert abs(got - src) <= src * 0.15, f"縦画が戻りきっていない: {src} -> {got}"

    ys = sorted({round(y) for x, y in f["glyf"]["uni65E5"].coordinates})
    assert ys[1] - ys[0] == 50, f"横画が動いた: {ys[:4]}"
    print(f"縦画 {src} -> 補正なし {naive_stem} -> 補正あり {got} / 横画 50 のまま")

    assert hmtx["uni3042.pwid"][0] == round(600 * 0.84), \
        f"pwid 形が変換から漏れている: {hmtx['uni3042.pwid']}"

    assert hmtx["uniFF28"][0] == round(1000 * 0.84), \
        f"全角Hが fwid 経由でラテン扱いされている: {hmtx['uniFF28']}"
    assert hmtx["uniFF28.pwid"][0] == round(700 * 0.84), \
        f"クロージャがラテン側へ漏れている: {hmtx['uniFF28.pwid']}"

    lookups = f["GPOS"].table.LookupList.Lookup
    vals = [v for lk in lookups for st in lk.SubTable
            for v in (st.Value if isinstance(getattr(st, "Value", None), list)
                      else [getattr(st, "Value", None)]) if v is not None]
    xadv = [v.XAdvance for v in vals if getattr(v, "XAdvance", None)]
    assert xadv and all(x == round(-100 * 0.84) for x in xadv), f"palt 未調整: {xadv}"
    print(f"palt: -100 -> {xadv[0]} / pwid 形の送り幅 {hmtx['uni3042.pwid'][0]}")

    assert hmtx["H"][0] == 400, hmtx["H"]
    assert hmtx["uni2460"][0] == round(1000 * 0.84), \
        f"レンジ外の和文用文字がラテン扱いされている: {hmtx['uni2460']}"
    assert hmtx["H.italic"][0] == 360, \
        f"イタリックが別ファイルから移植されていない: {hmtx['H.italic']}"
    assert hmtx["H.alt"][0] == 400, \
        f"GSUB 経由のラテンが差し替えられていない: {hmtx['H.alt']}"
    comps = glyf["Aacute"].components if glyf["Aacute"].isComposite() else []
    assert [c.glyphName for c in comps] == ["H"], "同じ形の輪郭が共有されていない"
    assert hmtx["Aacute"][0] == 400, hmtx["Aacute"]

    os2, hhea = f["OS/2"], f["hhea"]
    assert (os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap) == (880, -212, 0)
    assert (hhea.ascender, hhea.descender, hhea.lineGap) == (880, -212, 0), "hhea 未同期"
    assert os2.fsSelection & (1 << 7), "USE_TYPO_METRICS が立っていない"
    src_os2 = TTFont(jp_path_for_check)["OS/2"]
    assert os2.usWinAscent == max(880, src_os2.usWinAscent)
    assert os2.usWinDescent == max(212, src_os2.usWinDescent)
    assert os2.usWinAscent + os2.usWinDescent <= \
        max(880 + 212, src_os2.usWinAscent + src_os2.usWinDescent), "usWin* が増えている"

    n = f["name"]
    assert n.getDebugName(1) == "Test JP Condensed", n.getDebugName(1)
    assert n.getDebugName(2) == "Regular"
    assert n.getDebugName(16) is None and n.getDebugName(17) is None
    assert f["OS/2"].fsSelection & (1 << 6), "REGULAR ビットが立っていない"

    check_naming(jp, lat, ital)
    check_style_inherit(jp, lat)
    assert f["OS/2"].usWidthClass == 4, f["OS/2"].usWidthClass

    assert glyf["uni3042"].numberOfContours == 2

    check_holes(jp)
    check_min_counter()
    check_supplement()
    check_latin_additions()

    for name in ("uni53E3", "uni65E5"):
        g, (adv, lsb) = glyf[name], hmtx[name]
        rsb = adv - g.xMax
        assert abs(lsb - rsb) <= 2, f"{name} が送り箱の中央にない: 左 {lsb} / 右 {rsb}"
        assert g.xMin >= 0 and g.xMax <= adv, f"{name} が送り幅からはみ出している"
    print(f"口: 送り幅 {hmtx['uni53E3'][0]} / 左右アキ "
          f"{hmtx['uni53E3'][1]} : {hmtx['uni53E3'][0] - glyf['uni53E3'].xMax}")

    demogen.main(["--jp", jp, "--latin", lat, "--text", "日あHI 空",
                  "-o", os.path.join(HERE, "_demo.html")])
    html = open(os.path.join(HERE, "_demo.html"), encoding="utf-8").read()
    assert "/*__DATA__*/null" not in html and '"upem": 1000' in html

    print("\n自己テスト OK")


if __name__ == "__main__":
    main()
