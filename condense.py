"""和文グリフの輪郭変換と縦画補正。"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, fields

# パラメータ


@dataclass
class Params:
    """すべて em 比（upem 非依存）で持つ。"""

    width: float = 0.86

    height: float = 1.0

    counter_x: float = 0.12

    counter_y: float = 0.0

    face: float = 1.0

    stem: float = 0.0

    stem_comp: float = 1.0

    min_counter: float = 0.0

    gravity: float = 0.0

    center_x: float = 0.5
    center_y: float = 0.44

    advance: float | None = None

    latin_scale: float = 1.0

    def advance_ratio(self) -> float:
        return self.width if self.advance is None else self.advance

    def to_json(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2, ensure_ascii=False)
            f.write("\n")

    @classmethod
    def from_json(cls, path: str) -> "Params":
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        known = {f.name for f in fields(cls)}
        unknown = set(raw) - known
        if unknown:
            raise ValueError(f"未知のパラメータ: {', '.join(sorted(unknown))}")
        return cls(**raw)


# 中宮ワープ


def warp(t: float, c: float) -> float:
    """u=±1 を固定する奇関数。"""
    if c == 0.0:
        return t
    a = abs(t)
    if a <= 1.0:
        return math.copysign((1.0 - c) * a + c * a**3, t)
    return math.copysign(1.0 + (1.0 + 2.0 * c) * (a - 1.0), t)


def warp_deriv(t: float, c: float) -> float:
    """warp の傾き。"""
    if c == 0.0:
        return 1.0
    a = abs(t)
    if a <= 1.0:
        return (1.0 - c) + 3.0 * c * a * a
    return 1.0 + 2.0 * c


def _box(p: Params, upem: float, adv: float):
    """変換の軸と半幅を、そのグリフ自身の送り箱から決める。"""
    box = adv if adv and adv > 0 else upem
    return p.center_x * box, box / 2.0


def make_point_map(p: Params, upem: float, adv: float):
    cx, half = _box(p, upem, adv)
    cy = p.center_y * upem
    vhalf = upem / 2.0  # 縦は送り幅ではなく em が基準
    sx = p.width * p.face
    sy = p.height * p.face
    dy = p.gravity * upem
    cx_new = cx * p.advance_ratio()  # 縮んだ送り箱の中の同じ相対位置へ

    def fn(pt):
        x, y = pt
        u = warp((x - cx) / half, p.counter_x)
        v = warp((y - cy) / vhalf, p.counter_y)
        return (cx_new + u * half * sx, cy + v * vhalf * sy + dy)

    return fn


def make_stem_map(p: Params, upem: float, adv: float):
    """点ごとの押し出し量（変換前の x から決める）を返す関数。"""
    cx, half = _box(p, upem, adv)
    base = p.stem * upem * p.stem_comp
    sx = p.width * p.face

    def fn(pt):
        if base == 0.0:
            return 0.0
        local = warp_deriv((pt[0] - cx) / half, p.counter_x) * sx
        return max(0.0, base * (1.0 - local))

    return fn


# 輪郭処理

_PT_COUNT = {"moveTo": 1, "lineTo": 1}


def split_contours(value):
    out, cur = [], []
    for op, args in value:
        cur.append((op, args))
        if op in ("closePath", "endPath"):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def contour_to_struct(contour):
    """輪郭を (segs, pts) に分解する。"""
    segs, pts = [], []
    for op, args in contour:
        if op in _PT_COUNT:
            segs.append((op, 1))
            pts.append(tuple(args[0]))
        elif op == "curveTo":
            segs.append((op, len(args)))
            pts.extend(tuple(a) for a in args)
        elif op == "qCurveTo":
            a = list(args)
            if a and a[-1] is None:  # 全オフカーブの閉輪郭
                segs.append(("qCurveToNone", len(a) - 1))
                pts.extend(tuple(x) for x in a[:-1])
            else:
                segs.append((op, len(a)))
                pts.extend(tuple(x) for x in a)
        else:
            segs.append((op, 0))
    return segs, pts


def struct_to_ops(segs, pts):
    out, i = [], 0
    for op, n in segs:
        chunk = pts[i : i + n]
        i += n
        if op == "qCurveToNone":
            out.append(("qCurveTo", tuple(chunk) + (None,)))
        elif n == 0:
            out.append((op, ()))
        elif op in _PT_COUNT:
            out.append((op, (chunk[0],)))
        else:
            out.append((op, tuple(chunk)))
    return out


def _signed_area(pts) -> float:
    s = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return s / 2.0


def glyph_orientation(contours_pts) -> float:
    """グリフ全体のインク外向き方向を、面積最大の輪郭から決める。"""
    best, sign = 0.0, -1.0
    for pts in contours_pts:
        if len(pts) < 3:
            continue
        a = _signed_area(pts)
        if abs(a) > best:
            best, sign = abs(a), (1.0 if a > 0 else -1.0)
    return sign


_CORNER_COS = 0.9  # これより折れていたら角とみなす（約 26 度）


def _edge_normal_x(a, b, orient: float):
    """辺 a->b のインク外向き法線の x 成分と、単位接線を返す。"""
    tx, ty = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(tx, ty)
    if ln == 0.0:
        return None, None
    return orient * ty / ln, (tx / ln, ty / ln)


def offset_stems(pts, amounts, orient: float):
    """インク外向き法線の x 成分に比例して x 方向へ押し出す。"""
    n = len(pts)
    if n < 3 or not any(amounts):
        return pts
    out = []
    for i in range(n):
        cur = pts[i]
        nx_in, t_in = _edge_normal_x(pts[i - 1], cur, orient)
        nx_out, t_out = _edge_normal_x(cur, pts[(i + 1) % n], orient)

        if nx_in is None and nx_out is None:
            out.append(cur)
            continue
        if nx_in is None:
            nx = nx_out
        elif nx_out is None:
            nx = nx_in
        else:
            smooth = t_in[0] * t_out[0] + t_in[1] * t_out[1] >= _CORNER_COS
            if smooth:
                nx = (nx_in + nx_out) / 2.0
            else:
                nx = nx_in if abs(nx_in) >= abs(nx_out) else nx_out

        out.append((cur[0] + nx * amounts[i] / 2.0, cur[1]))
    return out


def condense_outline(value, p: Params, upem: float, adv: float = 0.0):
    """RecordingPen.value を長体化して返す。"""
    fn = make_point_map(p, upem, adv)
    amt = make_stem_map(p, upem, adv)
    contours = [contour_to_struct(c) for c in split_contours(value)]
    orient = glyph_orientation([pts for _, pts in contours])

    moved = [[fn(q) for q in pts] for _, pts in contours]
    amounts = [[amt(q) for q in pts] for _, pts in contours]
    if p.min_counter:
        limit_by_counter(moved, amounts, orient, upem, p.min_counter * upem)

    out = []
    for (segs, _), pts, amt_list in zip(contours, moved, amounts):
        out.extend(struct_to_ops(segs, offset_stems(pts, amt_list, orient)))
    return out


# ステム実測


def vertical_edges(contours_pts, orient: float, upem: float, minlen_em=0.08):
    """輪郭から縦エッジを拾い、左右に分ける。"""
    tol = upem * 0.012
    minlen = upem * minlen_em
    lefts, rights = [], []
    for ci, pts in enumerate(contours_pts):
        n = len(pts)
        for i in range(n):
            j = (i + 1) % n
            x0, y0 = pts[i]
            x1, y1 = pts[j]
            if abs(x1 - x0) > tol or abs(y1 - y0) < minlen:
                continue
            edge = ((x0 + x1) / 2.0, min(y0, y1), max(y0, y1), ci, i, j)
            (rights if orient * (y1 - y0) > 0 else lefts).append(edge)
    return lefts, rights, minlen


def _nearest(frm, to_sorted, minlen: float, forward: bool):
    """frm から見て forward 方向で、y 範囲が重なる直近の辺までの距離。"""
    fx, fa, fb = frm[0], frm[1], frm[2]
    seq = to_sorted if forward else reversed(to_sorted)
    for tx, ta, tb, *_ in seq:
        if (tx <= fx) if forward else (tx >= fx):
            continue
        if min(fb, tb) - max(fa, ta) < minlen * 0.5:
            continue
        return abs(tx - fx)
    return None


def stem_widths(value, upem: float):
    """輪郭から縦画（黒）の幅の候補を拾う。"""
    contours = [contour_to_struct(c) for c in split_contours(value)]
    pts_only = [pts for _, pts in contours]
    orient = glyph_orientation(pts_only)
    lefts, rights, minlen = vertical_edges(pts_only, orient, upem)
    rights_sorted = sorted(rights, key=lambda e: e[0])
    out = []
    for e in lefts:
        w = _nearest(e, rights_sorted, minlen, forward=True)
        if w is not None:
            out.append(w)
    return out


def counter_widths(contours_pts, orient: float, upem: float):
    """縦画と縦画の間の白（カウンター）の幅を拾う。"""
    lefts, rights, minlen = vertical_edges(contours_pts, orient, upem)
    lefts_sorted = sorted(lefts, key=lambda e: e[0])
    out = []
    for e in rights:
        g = _nearest(e, lefts_sorted, minlen, forward=True)
        if g is not None:
            out.append(g)
    return out


def limit_by_counter(contours_pts, amounts, orient: float, upem: float,
                     floor: float) -> None:
    """白が足りない場所では押し出し量を切り詰める（amounts を書き換える）。"""
    lefts, rights, minlen = vertical_edges(contours_pts, orient, upem)
    lefts_sorted = sorted(lefts, key=lambda e: e[0])
    rights_sorted = sorted(rights, key=lambda e: e[0])

    caps: dict[tuple[int, int], float] = {}

    def note(edge, gap):
        if gap is None:
            return
        cap = max(0.0, gap - floor)
        ci, i, j = edge[3], edge[4], edge[5]
        for k in (i, j):
            key = (ci, k)
            caps[key] = cap if key not in caps else min(caps[key], cap)

    for e in rights:  # 右エッジから見て右側の白
        note(e, _nearest(e, lefts_sorted, minlen, forward=True))
    for e in lefts:   # 左エッジから見て左側の白
        note(e, _nearest(e, rights_sorted, minlen, forward=False))

    for (ci, k), cap in caps.items():
        if amounts[ci][k] > cap:
            amounts[ci][k] = cap


def measure_stem_auto(glyph_set, names, upem: float, sample: int = 400):
    """多数のグリフから縦画の幅の最頻値を取る。"""
    from collections import Counter

    from fontTools.pens.recordingPen import DecomposingRecordingPen

    hist: Counter = Counter()
    for name in names[:sample]:
        if name not in glyph_set:
            continue
        pen = DecomposingRecordingPen(glyph_set)
        glyph_set[name].draw(pen)
        for w in stem_widths(pen.value, upem):
            hist[round(w)] += 1
    if not hist:
        return None, hist
    best = max(hist, key=lambda v: sum(hist[v + d] for d in (-1, 0, 1)))
    return best / upem, hist


def measure_stem(glyph_set, glyph_name: str, upem: float):
    """参照グリフ 1 つの縦画幅。"""
    from fontTools.pens.recordingPen import DecomposingRecordingPen

    if glyph_name not in glyph_set:
        return None
    pen = DecomposingRecordingPen(glyph_set)
    glyph_set[glyph_name].draw(pen)
    widths = stem_widths(pen.value, upem)
    return min(widths) if widths else None


def auto_stem(glyph_set, upem: float, ref: str = "I"):
    """参照グリフから基準ステム幅を em 比で返す。"""
    w = measure_stem(glyph_set, ref, upem)
    return None if not w else w / upem
