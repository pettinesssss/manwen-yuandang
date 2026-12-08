"""穆麟德拉丁转写 → 满文 Unicode（蒙古文区块），给合成页渲染用。

用法：from manchu_script import to_manchu;  to_manchu("han hendume")
规则（Claude 定）：照 mic7ch 真实单词数据的写法逐字母对应（r 用蒙古文 RA U+1837，f 在 i/o/u/ū 前用 WA）；ng 是一个字母；
k' g' h' ts' ts dz ž sy c' 这几个拼汉语借词的字母也照对应码位。认不出的字符原样留着（标点、数字）。
去圈点（老满文）不在这里做：换字母会把 ke/ge/he 的字身一起换错，改成出字以后按图抹掉圈和点，见 synth_pages.py 的 drop_dots。
"""
import re
import unicodedata

L = {
    "a": "ᠠ", "e": "ᡝ", "i": "ᡳ", "o": "ᠣ", "u": "ᡠ", "ū": "ᡡ",
    "n": "ᠨ", "ng": "ᠩ", "k": "ᡴ", "g": "ᡤ", "h": "ᡥ", "b": "ᠪ",
    "p": "ᡦ", "s": "ᠰ", "š": "ᡧ", "t": "ᡨ", "d": "ᡩ", "l": "ᠯ",
    "m": "ᠮ", "c": "ᠴ", "j": "ᠵ", "y": "ᠶ", "r": "ᠷ", "f": "ᡶ",
    "w": "ᠸ", "k'": "ᠺ", "g'": "ᡬ", "h'": "ᡭ", "ts'": "ᡮ", "ts": "ᡮ",
    "dz": "ᡯ", "ž": "ᡷ", "sy": "ᠰᠶ", "c'": "ᡱ", "z": "ᡯ",
}
TOKEN = re.compile(r"ts'|ts|dz|sy|ng|[kgch]'|[a-zūšž]")


def word(w):
    out = []
    toks = TOKEN.findall(w)
    for i, t in enumerate(toks):
        # f 在 i、o、u、ū 前写成 w 那个字母的样子（满文的写法规矩；mic7ch 数据也这么编）
        out.append(L["w"] if t == "f" and i + 1 < len(toks) and toks[i + 1] in ("i", "o", "u", "ū") else L[t])
    return "".join(out)


def to_manchu(text):
    """整段转写转满文，空格、标点照留。"""
    text = unicodedata.normalize("NFC", text.lower())
    return re.sub(r"[a-zūšž']+", lambda m: word(m.group(0)), text)
