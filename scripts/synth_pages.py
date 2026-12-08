"""合成训练页：拿乾隆本（MANROTO 归一稿）的文字，用满文字体竖排渲染成整页图，标签就是那段转写。

用法：
  uv run python scripts/synth_pages.py <输出目录> <页数> [--seed N] [--sample] [--workers N]
  --sample 只出几页给人看（不写 jsonl）。
出来的是 <输出目录>/img/s00001.jpg …，和 <输出目录>/synth.jsonl（格式同 01_data_prep/datasets/train.jsonl）。

第二版做法（Claude 定，2026-12-01；第一版的页 01_data_prep/synth/v1 每页字太少、没有标点和涂改、去圈点的字形换错了）：
- 文字只取乾隆本太祖朝第 17 卷以后和天聪、崇德两朝：第 1–16 卷对应广禄本《荒字》《昃字》（验证集就在里面），整段不用，免得模型背内容。
- 每页随机取一段连续的文字，按真页的尺寸、列距、字的疏密排成竖列，从左往右；一半的页在 4 段里挑生僻词（多是人名、地名）最多的一段。
- 字形：HarfBuzz 排版，FreeType 出字，横着排好再顺时针转 90 度就是竖排。八成的页去掉圈点（老满文）：
  字照有圈点的样子排好，再把和字身不相连的小圈、小点从图上抹掉，所以 ke/ge/he 的字身不会变；只有 š→s、ū→o、词首 j→y 在文字上换。
- 手写味：每个词自己的长短、宽窄、歪斜、倾斜，词尾随机带长拖笔，整页弹性变形，墨色有浓有淡。
- 标点、圆圈、涂抹、旁边补的小字都画出来，标签照广禄本的写法：`,` `.` `○` `[DEL: 词]` `[INSERT: 词]`。
  标点加在哪、涂哪几个词、哪几个词写到旁边，是脚本随机定的（比例参照训练集 315 面），只为教模型"看到这种样子写这种记号"。
标签里的词来自 MANROTO 原文，由脚本原样搬，不经 Claude 生成或改写（v2_1.md 3.3）。
"""
import argparse
import json
import random
import re
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import cv2
import freetype
import numpy as np
import uharfbuzz as hb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_datasets import PROMPT  # noqa: E402
from manchu_script import word as to_script  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MANROTO = ROOT / "04_diff_and_qa/qianlong_index/manroto_norm.tsv"
FONTS = [ROOT / "00_raw_sources/fonts/noto/NotoSansMongolian/unhinted/ttf/NotoSansMongolian-Regular.ttf",
         Path("C:/Windows/Fonts/monbaiti.ttf")]
SKIP_VOLS = range(101, 117)  # 太祖朝第 1–16 卷
WORD = re.compile(r"^[a-zūšž']+$")
CIRCLE = "○"
BASE = 64  # 出字的基准字号，排页时再缩放
PAUSE = ("bi", "ha", "he", "ho", "kū", "gi", "ci", "me", "re", "ra", "ai", "de")  # 后面常断句的词尾


def load_stream():
    """乾隆本可用部分的词流：[(词, 是否条目开头), …]，跨行连起来。"""
    out = []
    for line in MANROTO.read_text(encoding="utf-8").splitlines()[1:]:
        loc, vol, page, ln, text, marks = (line.split("\t") + [""] * 6)[:6]
        if not loc.isdigit() or int(loc) // 1000000 in SKIP_VOLS:
            continue
        starts = {int(m.split("@")[1]) for m in marks.split() if m.startswith("#@")}
        for i, w in enumerate(text.split()):
            if WORD.match(w):
                out.append((w, i in starts))
    return out


def drop_dots(img):
    """抹掉和字身不相连的小圈、小点（老满文没有圈点）。"""
    n, lab, st, _ = cv2.connectedComponentsWithStats((img > 60).astype(np.uint8), connectivity=8)
    if n <= 2:
        return img
    out = img.copy()
    big = st[1:, cv2.CC_STAT_AREA].max()
    for k in range(1, n):
        w, h, area = st[k, cv2.CC_STAT_WIDTH], st[k, cv2.CC_STAT_HEIGHT], st[k, cv2.CC_STAT_AREA]
        if area < big and max(w, h) < BASE * 0.34:
            out[cv2.dilate((lab == k).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = 0
    return out


class Font:
    def __init__(self, path):
        blob = hb.Blob.from_file_path(str(path))
        self.hbface = hb.Face(blob)
        self.hbfont = hb.Font(self.hbface)
        self.upem = self.hbface.upem
        self.ft = freetype.Face(str(path))
        self.ft.set_pixel_sizes(0, BASE)
        self.cache = {}
        ws = ["kemuni", "geren", "gurun", "hendume", "doro", "taiji", "cooha", "niyalma"]
        self.adv = sum(self.word_bitmap(w, False)[0].shape[1] for w in ws) / sum(map(len, ws))  # 一个字母平均多长

    def word_bitmap(self, w, dotless):
        """横排一个词，返回灰度图（0 白 255 墨）和基线位置，字号 BASE。"""
        key = (w, dotless)
        if key in self.cache:
            return self.cache[key]
        src = w
        if dotless:
            src = src.replace("š", "s").replace("ū", "o")
            src = "y" + src[1:] if src[0] == "j" else src
        buf = hb.Buffer()
        buf.add_str(to_script(src))
        buf.guess_segment_properties()
        hb.shape(self.hbfont, buf, {})
        sc = BASE / self.upem
        glyphs, x = [], 0.0
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            self.ft.load_glyph(info.codepoint, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)  # Mongolian Baiti 带微调指令会报 invalid reference
            g = self.ft.glyph
            bm = g.bitmap
            arr = np.array(bm.buffer, dtype=np.uint8).reshape(bm.rows, bm.width) if bm.rows else None
            glyphs.append((arr, x + pos.x_offset * sc + g.bitmap_left, -pos.y_offset * sc - g.bitmap_top))
            x += pos.x_advance * sc
        top = min((gy for a, gx, gy in glyphs if a is not None), default=0)
        bot = max((gy + a.shape[0] for a, gx, gy in glyphs if a is not None), default=1)
        wd, h = int(np.ceil(x)) + 2, int(bot - top) + 2
        img = np.zeros((h, wd), np.uint8)
        for a, gx, gy in glyphs:
            if a is None:
                continue
            x0, y0 = int(round(gx)), int(round(gy - top))
            x0 = max(0, min(x0, wd - a.shape[1]))
            y0 = max(0, min(y0, h - a.shape[0]))
            reg = img[y0:y0 + a.shape[0], x0:x0 + a.shape[1]]
            np.maximum(reg, a[:reg.shape[0], :reg.shape[1]], out=reg)
        if dotless:
            img = drop_dots(img)
        self.cache[key] = (img, -top)
        return self.cache[key]


class Style:
    """一页的笔迹：字多长多宽、歪多少、拖笔多不多。"""

    def __init__(self, rng, fonts, pitch, letter):
        self.font = rng.choice(fonts)
        self.sx = letter / self.font.adv
        self.sy = min(self.sx * rng.uniform(1.15, 2.0), pitch * 0.62 / (BASE * 0.95))
        self.shear, self.tilt = rng.uniform(-0.45, 0.45), rng.uniform(-0.05, 0.16)
        self.tail = rng.choice((0.0, 0.2, 0.45, 0.6))
        self.pen = max(1.0, letter * rng.uniform(0.14, 0.26))
        self.dotless = rng.random() < 0.8
        self.stray = 0.15 if rng.random() < 0.2 else 0.0  # 去圈点的页里偶尔有几个带圈点的词
        self.letter = letter


def put(canvas, img, x, y):
    """把小图按最大值叠到画布上，出界的部分裁掉。"""
    h, w = img.shape
    H, W = canvas.shape
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 > x0 and y1 > y0:
        reg = canvas[y0:y1, x0:x1]
        np.maximum(reg, img[y0 - y:y1 - y, x0 - x:x1 - x], out=reg)


def word_img(w, st, rng, small=1.0):
    """一个词的手写样图：返回（图，词的长度，基线在图里的位置，左边留白）。"""
    dl = st.dotless and rng.random() >= st.stray
    src, bl = st.font.word_bitmap(w, dl)
    sx, sy = st.sx * small * rng.uniform(0.88, 1.15), st.sy * small * rng.uniform(0.88, 1.12)
    sh, ti = st.shear + rng.gauss(0, 0.08), st.tilt + rng.gauss(0, 0.03)
    L = src.shape[1] * sx
    pad = int(st.letter * 3)
    h_in = int(src.shape[0] * sy + abs(ti) * L) + 2 * pad
    w_in = int(L) + 2 * pad
    by = pad + bl * sy + max(0, -ti) * L
    # 横排坐标：x 沿列往下，y 往上是列的右边
    M = np.array([[sx, -sh * sy, pad + sh * sy * bl], [ti * sx, sy, by - bl * sy]], np.float32)
    out = cv2.warpAffine(src, M, (w_in, h_in), flags=cv2.INTER_LINEAR)
    if rng.random() < st.tail:  # 词尾拖笔：从最末的墨点甩出去一段弧
        ys, xs = np.nonzero(out > 100)
        if len(xs):
            k = int(np.argmax(xs))
            x0, y0 = float(xs[k]), float(ys[k])
            up = -1 if y0 < by else 1
            ln, bend = st.letter * rng.uniform(1.0, 3.0), rng.uniform(0.2, 1.0) * up
            t = np.linspace(0, 1, 14)
            px, py = x0 + ln * t * (1 - 0.35 * t), y0 + ln * bend * t ** 1.5
            for i in range(13):
                cv2.line(out, (int(px[i]), int(py[i])), (int(px[i + 1]), int(py[i + 1])), 255,
                         max(1, int(round(st.pen * (1 - 0.6 * t[i])))), cv2.LINE_AA)
    return out, L, by, pad


def dots(kind, st, rng):
    """标点：一点、两点（并排）、四点。"""
    r = max(1, int(round(st.pen * rng.uniform(0.55, 0.9))))
    g = st.letter * rng.uniform(0.45, 0.8)
    s = int(g * 3 + 4 * r + 4)
    img = np.zeros((s, s), np.uint8)
    c = s / 2
    at = {1: [(0, 0)], 2: [(0.15, -0.5), (-0.15, 0.5)], 4: [(-0.9, 0), (0, -0.7), (0, 0.7), (0.9, 0)]}[kind]
    for dx, dy in at:
        p = (int(c + dx * g + rng.uniform(-1, 1)), int(c + dy * g + rng.uniform(-1, 1)))
        cv2.ellipse(img, p, (r + rng.randint(0, 1), r), rng.randint(0, 180), 0, 360, 255, -1, cv2.LINE_AA)
    return img


def strike(canvas, x0, x1, y, hw, st, rng):
    """涂掉一段：粗黑涂抹，或者一两道粗线。"""
    x0, x1 = x0 - st.letter * 0.2, x1 + st.letter * 0.1
    kind = rng.random()
    if kind < 0.6:
        hw *= rng.uniform(0.45, 0.95)
        n = max(6, int((x1 - x0) / (st.pen * 1.2)))
        pts = [(int(x0 + (x1 - x0) * i / n + rng.gauss(0, 1.5)), int(y + (hw if i % 2 else -hw) * rng.uniform(0.6, 1.1)))
               for i in range(n + 1)]
        cv2.polylines(canvas, [np.array(pts, np.int32)], False, 255, max(2, int(st.pen * rng.uniform(1.1, 2.2))), cv2.LINE_AA)
        if rng.random() < 0.6:
            cv2.line(canvas, (int(x0), int(y)), (int(x1), int(y + rng.gauss(0, 2))), 255,
                     max(3, int(hw * rng.uniform(0.6, 1.3))), cv2.LINE_AA)
    else:
        for _ in range(1 if kind < 0.85 else 2):
            cv2.line(canvas, (int(x0), int(y + rng.gauss(0, hw * 0.25))), (int(x1), int(y + rng.gauss(0, hw * 0.25))), 255,
                     max(2, int(st.pen * rng.uniform(1.2, 3.0))), cv2.LINE_AA)


def plan(stream, pos, rng, limit):
    """把一段词流编成排版单子：('○',)、('w', 词, 标点)、('del', [词])、('ins', [词])。"""
    p_del = rng.choice((0, 0, 0.012, 0.025, 0.05))
    p_ins = rng.choice((0, 0, 0.004, 0.01, 0.02))
    out, i, end = [], pos, min(len(stream), pos + limit)
    while i < end:
        w, start = stream[i]
        if start:
            out.append(("○",))
        n = 0
        if rng.random() < p_del:
            n, kind = rng.choices((1, 2, 3, 5, 8), (60, 20, 10, 7, 3))[0], "del"
        elif rng.random() < p_ins:
            n, kind = rng.choice((1, 2, 3, 3, 4, 5, 7)), "ins"
        if n and i + n < end and not any(s for _, s in stream[i + 1:i + n]):
            out.append((kind, [x for x, _ in stream[i:i + n]]))
            i += n
            if kind == "del" and rng.random() < 0.15 and not stream[i][1]:
                out.append(("ins", [stream[i][0]]))
                i += 1
            continue
        nxt = i + 1 < len(stream) and stream[i + 1][1]
        mark = ""
        if rng.random() < (0.75 if nxt else 0.24 if w.endswith(PAUSE) else 0.03):
            mark = "." if nxt or rng.random() < 0.35 else ","
        out.append(("w", w, mark))
        i += 1
    return out


def render_page(stream, pos, fonts, rng, sizes):
    """从词流 pos 处开始排一页，返回（图，标签，用掉的单子条数）。"""
    W, H = rng.choice(sizes)
    ncols = max(1, round(W / rng.uniform(78, 108)))
    pitch = W / (ncols + rng.uniform(0.1, 0.7))
    letter = rng.uniform(9.5, 16.5) * max(0.7, H / 1400)  # 一个字母沿列占多长；真页约 12–14
    st = Style(rng, fonts, pitch, letter)
    top, bot = H * rng.uniform(0.01, 0.05), H * rng.uniform(0.01, 0.07)
    items = plan(stream, pos, rng, 600)
    ink = np.zeros((W, H), np.uint8)  # 横排：行 = 将来的列；第一列放最底下，转完在最左
    label, k, fade = [], 0, 1.0
    used_cols = rng.randint(max(1, ncols - 2), ncols) if rng.random() < 0.25 else ncols  # 有的页最后几列空着
    x_off = rng.uniform(0.35, 0.65)
    space = letter * rng.uniform(0.5, 1.3)

    def ink_word(w, x, base, small=1.0):
        nonlocal fade
        img, L, by, pad = word_img(w, st, rng, small)
        fade = 1.0 if rng.random() < 0.06 else max(0.55, fade * rng.uniform(0.97, 1.005))  # 蘸一次墨，越写越淡
        put(ink, (img * fade).astype(np.uint8), int(x) - pad, int(base - by))
        return L

    def length(w, small=1.0):
        return st.font.word_bitmap(w, st.dotless)[0].shape[1] * st.sx * small * 1.02

    for c in range(used_cols):
        base0 = W - (c + x_off) * pitch
        slope, wob, ph = rng.uniform(-0.02, 0.02), rng.uniform(0, letter * 0.35), rng.uniform(0, 6)
        x = top + (rng.uniform(0, H * 0.05) if rng.random() < 0.3 else rng.uniform(0, letter))
        col_end = H - bot - (rng.uniform(0, H * 0.04) if rng.random() < 0.3 else 0)
        side_free, first = 0.0, True  # side_free：旁边小字写到哪了，下一处旁补要排在它后面
        while k < len(items):
            it = items[k]
            base = base0 + slope * x + wob * np.sin(x / H * 5 + ph)
            if it[0] == "○":
                r = int(letter * rng.uniform(0.45, 0.8))
                if x + 2 * r + letter * 8 > col_end and not first:
                    break
                cv2.ellipse(ink, (int(x + r), int(base)), (r, max(2, int(r * rng.uniform(0.8, 1.2)))), 0, 0, 360, 255,
                            max(1, int(round(st.pen))), cv2.LINE_AA)
                label.append(CIRCLE)
                x += 2 * r + space
            elif it[0] == "w":
                _, w, mark = it
                if x + length(w) > col_end and not first:
                    break
                x += ink_word(w, x, base) + space * rng.uniform(0.6, 1.3)
                if mark:
                    d = dots(rng.choice((1, 2, 2)) if mark == "," else rng.choice((2, 2, 2, 4)), st, rng)
                    put(ink, d, int(x - space * 0.4), int(base - d.shape[0] / 2 + rng.gauss(0, letter * 0.3)))
                    x += letter * rng.uniform(0.6, 1.4)
                label.append(w + mark)
            elif it[0] == "del":
                ws = it[1]
                if x + sum(length(w) + space for w in ws) > col_end:
                    if not first:
                        break
                    ws = ws[:1]
                x0 = x
                for w in ws:
                    x += ink_word(w, x, base) + space
                strike(ink, x0, x - space, base - BASE * st.sy * 0.18, BASE * st.sy * 0.32, st, rng)
                label.append("[DEL: " + " ".join(ws) + "]")
            else:
                ws, small = it[1], rng.uniform(0.6, 0.85)
                sx = max(x - letter * rng.uniform(0, 3), side_free)
                while len(ws) > 1 and sx + sum(length(w, small) + space * 0.6 for w in ws) > H - 4:
                    ws = ws[:-1]
                if sx + length(ws[0], small) > H - 4:  # 旁边写不下了，这处不补
                    k += 1
                    continue
                side = base - pitch * rng.uniform(0.42, 0.55) * (1 if rng.random() < 0.8 else -1)  # 多写在右边
                side = min(max(side, letter * 1.5), W - letter * 1.5)
                if rng.random() < 0.5:  # 插入处画个小叉
                    mx, my, r = int(x), int(base - pitch * 0.25), max(3, int(letter * 0.5))
                    for p, q in (((mx - r, my), (mx + r, my)), ((mx, my - r), (mx, my + r))):
                        cv2.line(ink, p, q, 255, max(1, int(st.pen * 0.7)), cv2.LINE_AA)
                for w in ws:
                    sx += ink_word(w, sx, side, small) + space * 0.6
                side_free = sx
                label.append("[INSERT: " + " ".join(ws) + "]")
            first = False
            k += 1
        if k >= len(items):
            break
    page = cv2.rotate(ink, cv2.ROTATE_90_CLOCKWISE)  # 横排顺时针转 90 度 = 竖排，行变列、从左往右
    return augment(page, rng, letter), " ".join(label), k


def elastic(ink, rng, letter):
    """随机的平滑扭曲，让每个字形都有点走样，近似手写（幅度按字的大小算）。"""
    h, w = ink.shape
    g = np.random.default_rng(rng.randint(0, 1 << 30))
    amp, sig = letter * rng.uniform(0.12, 0.38), letter * rng.uniform(0.7, 1.8)
    dx = cv2.GaussianBlur(g.normal(0, 1, (h, w)).astype(np.float32), (0, 0), sig)
    dy = cv2.GaussianBlur(g.normal(0, 1, (h, w)).astype(np.float32), (0, 0), sig)
    dx *= amp / (2.5 * dx.std() + 1e-6)
    dy *= amp / (2.5 * dy.std() + 1e-6)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    return cv2.remap(ink, xx + dx, yy + dy, cv2.INTER_LINEAR, borderValue=0)


def augment(ink, rng, letter):
    ink = elastic(ink, rng, letter)
    k = rng.choice((0, 1, 1, 2)) if letter > 11 else rng.choice((0, 0, 1))  # 笔画粗细
    if k:
        ink = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k + 1, k + 1)))
    h, w = ink.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), rng.uniform(-1.2, 1.2), 1.0)
    ink = cv2.warpAffine(ink, M, (w, h), borderValue=0)
    g = np.random.default_rng(rng.randint(0, 1 << 30))
    a = np.clip(ink.astype(np.float32) / 255 * rng.uniform(1.0, 1.5), 0, 1) * rng.uniform(0.8, 1.0)
    bg = np.full((h, w), rng.uniform(215, 248), np.float32)  # 影印本，灰度
    bg += cv2.GaussianBlur(g.normal(0, 1, (h, w)).astype(np.float32), (0, 0), rng.uniform(8, 30)) * rng.uniform(30, 120)
    img = bg * (1 - a) + rng.uniform(5, 45) * a
    if rng.random() < 0.4:  # 影印的墨点
        n = int(h * w * rng.uniform(0.00002, 0.0004))
        for y, x in zip(g.integers(0, h, n), g.integers(0, w, n)):
            img[y:y + rng.randint(1, 2), x:x + rng.randint(1, 3)] = rng.uniform(40, 170)
    if rng.random() < 0.7:
        img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.3, 0.9))
    img += g.normal(0, rng.uniform(1, 7), img.shape)
    return cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


def real_sizes():
    """真页尺寸（宽，高），从训练集的单页图读。"""
    sizes = []
    for l in (ROOT / "01_data_prep/datasets/train.jsonl").read_text(encoding="utf-8").splitlines():
        im = cv2.imread(str(ROOT / json.loads(l)["image"]), cv2.IMREAD_GRAYSCALE)
        if im is not None:
            sizes.append((im.shape[1], im.shape[0]))
    return sizes


G = {}


def setup():
    G["stream"] = load_stream()
    G["fonts"] = [Font(f) for f in FONTS if f.exists()]
    G["sizes"] = real_sizes()
    freq = Counter(w for w, _ in G["stream"])
    G["rare"] = np.cumsum([0] + [freq[w] <= 8 for w, _ in G["stream"]])


def one(job):
    """出第 k 页。每页的随机数只由种子和页号定，几个进程跑结果都一样。"""
    k, seed, out = job
    rng = random.Random(seed * 1000003 + k)
    stream, rare = G["stream"], G["rare"]
    cand = [rng.randrange(0, len(stream) - 3000) for _ in range(4 if rng.random() < 0.5 else 1)]
    pos = max(cand, key=lambda p: rare[p + 120] - rare[p])
    img, label, _ = render_page(stream, pos, G["fonts"], rng, G["sizes"])
    p = Path(out) / "img" / f"s{k:05d}.jpg"
    cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 78])
    return {"id": f"s{k:05d}", "image": str(p.relative_to(ROOT)).replace("\\", "/"), "prompt": PROMPT, "label": label}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("n", type=int)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    out = ROOT / a.out
    (out / "img").mkdir(parents=True, exist_ok=True)
    jobs = [(k, a.seed, str(out)) for k in range(1, a.n + 1)]
    recs = []
    with Pool(a.workers, initializer=setup) as pool:
        for r in pool.imap(one, jobs, chunksize=8):
            recs.append(r)
            if len(recs) % 500 == 0:
                print(f"{len(recs)}/{a.n}", flush=True)
    if not a.sample:
        with open(out / "synth.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    ls = sorted(len(r["label"]) for r in recs)
    print(f"{len(recs)} 页，每页字数中位 {ls[len(ls) // 2]}（最少 {ls[0]}，最多 {ls[-1]}）")


if __name__ == "__main__":
    main()
