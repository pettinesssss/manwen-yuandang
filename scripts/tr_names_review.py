"""出给制作人挑写法的专名短表（2026-12-07，做法 Claude 定）。

先跑 tr_names.py --all，再跑本脚本。取 names_table.csv 里"写法不统一"、出现 20 页以上的存疑专名，
每种写法列次数、出现在哪几册、一句白话例子；默认选用得最多的写法。制作人点选后按"存下来"，
浏览器下载 names_decided_review.json，交回后并进 05_translation/glossary/names_decided.json。

用法：python scripts/tr_names_review.py [--min-pages 20]
输出：05_translation/run/names_pick.html
"""
import csv
import html
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_card as tc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "05_translation" / "run"
DECIDED = ROOT / "05_translation" / "glossary" / "names_decided.json"
LATER = ROOT / "00_raw_sources" / "later_texts"  # dl_wikisource.py 下的实录、清史稿


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    mp = int(sys.argv[sys.argv.index("--min-pages") + 1]) if "--min-pages" in sys.argv else 20
    rows = [r for r in csv.DictReader(open(RUN / "names_table.csv", encoding="utf-8-sig"))
            if r["判定"] == "存疑" and "写法不统一" in r["存疑原因"] and int(r["页数"]) >= mp]
    want = {r["满文"] for r in rows}
    books = ["huang", "ze"] + [r["ce"] for r in csv.DictReader(open(ROOT / "01_data_prep" / "ce_list.csv", encoding="utf-8"))
                               if r["ce"] not in ("荒字", "昃字")]
    show = {"huang": "荒字", "ze": "昃字"}
    ce = defaultdict(lambda: defaultdict(Counter))  # 满文 -> 写法 -> 册 -> 次数
    ex = defaultdict(dict)  # 满文 -> 写法 -> 例句
    for b in books:
        for f in sorted((RUN / b / "out").glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            gl, bh = d.get("gloss", []), str(d.get("baihua", ""))
            for n in d.get("names", []):
                i, zh = n.get("i"), str(n.get("zh") or "").strip()
                if not isinstance(i, int) or isinstance(i, bool) or not (0 <= i < len(gl)) or not zh:
                    continue
                tok = tc.norm(gl[i].get("tok", ""))
                if tok not in want:
                    continue
                ce[tok][zh][show.get(b, b)] += 1
                if zh not in ex[tok] and zh in bh:
                    k = bh.find(zh)
                    ex[tok][zh] = f"{show.get(b, b)} {f.stem}：…{bh[max(0, k - 18):k + len(zh) + 18]}…"
    decided = json.loads(DECIDED.read_text(encoding="utf-8")) if DECIDED.exists() else {}
    sl = "".join(LATER.joinpath(f).read_text(encoding="utf-8") for f in ("滿洲實錄.txt", "太祖實錄.txt", "太宗實錄.txt"))
    qs = LATER.joinpath("清史稿.txt").read_text(encoding="utf-8")
    data = []
    for r in rows:
        tok = r["满文"]
        ws = [(z, int(c)) for z, c in re.findall(r"(.+?)\((\d+)\)(?:；|$)", r["各写法和次数"])][:8]
        lt = {z: (sl.count(z), qs.count(z)) for z, _ in ws}
        # 默认（2026-12-07，制作人同意按后世文本定，比法 Claude 定）：只在两个字以上、占原档译文一成以上的写法里比，
        # 先比实录（年代近）再比清史稿；后世书里都没有就用原档译文里最多的。单字、零星写法照字面数会被常用词撑大（夏、大）
        tot = sum(c for _, c in ws)
        cand = [w for w in ws if len(w[0]) >= 2 and w[1] * 10 >= tot] or ws[:1]
        best = max(cand, key=lambda w: (lt[w[0]][0], lt[w[0]][1], w[1]))[0] if any(sum(lt[w[0]]) for w in cand) else ws[0][0]
        data.append({"m": tok, "type": r["类型"], "pages": int(r["页数"]), "dict": r["词典原样"] or r["词典换拼"],
                     "pre": decided.get(tok, ""), "best": best,
                     "ws": [{"z": z, "n": c, "ce": "、".join(f"{k}{v}" for k, v in ce[tok][z].most_common(4))
                             + ("等" if len(ce[tok][z]) > 4 else ""), "ex": ex[tok].get(z, ""), "sl": lt[z][0], "qs": lt[z][1]} for z, c in ws]})
    data.sort(key=lambda d: (d["best"] == d["ws"][0]["z"], -d["pages"]))  # 后世书和原档译文意见不一的排前面
    print(f"后世书和原档译文最多的写法不一样：{sum(d['best'] != d['ws'][0]['z'] for d in data)} 行")
    page = TEMPLATE.replace("__N__", str(len(data))).replace("__MP__", str(mp)).replace(
        "__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    (RUN / "names_pick.html").write_text(page, encoding="utf-8")
    print(f"短表 {len(data)} 行，写出 {RUN / 'names_pick.html'}")


TEMPLATE = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>专名挑写法</title>
<style>
body{margin:0;font:14px/1.6 "Microsoft YaHei",sans-serif;background:#fbfaf7;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:12px 20px;z-index:2}
h1{font-size:19px;margin:0 0 4px}.meta{font-size:13px;color:#555}
button{font-size:15px;padding:6px 16px;margin-right:10px;cursor:pointer}
.row{background:#fff;border:1px solid #e3e0d8;margin:10px 20px;padding:10px 14px;border-radius:4px}
.row.changed{border-left:5px solid #c47f00}.row.ctx{border-left:5px solid #2a6fb0}.row.out{border-left:5px solid #999}
.hd{font-weight:bold}.hd .m{font-family:Consolas,monospace;font-size:15px}.hd .s{font-weight:normal;color:#666;font-size:12px;margin-left:8px}
label{display:block;margin:2px 0;cursor:pointer}.c{color:#777;font-size:12px}.ex{color:#555;font-size:12px;margin-left:24px}
input[type=text]{width:12em}.tip{color:#a33;font-size:13px;margin:2px 0}
</style>
<header><h1>专名挑写法（__N__ 个，出现 __MP__ 页以上、写法不统一的）</h1>
<div class="meta">每个专名默认选后世书（满洲实录、太祖实录康熙本、太宗实录、清史稿）里出现最多的写法，后世书里都没有的选原档译文里用得最多的（单字和零星写法不参加比）。前面红字标"请看一眼"的，是后世书和原档译文意见不一的，排在最前；后面那些两边一致，可以快速翻过。要改就点别的写法，或在"自己填"里写；两个都对、要看上下文的选"看上下文"（不进表）；不该当专名的选"不进表"。
橙边 = 改过默认，蓝边 = 看上下文，灰边 = 不进表。选的东西浏览器会自动记着，关了再开还在。看完按"存下来"，把下载的 names_decided_review.json 交给 Claude。</div>
<div style="margin-top:8px"><button onclick="save()">存下来</button><span id="cnt" class="meta"></span></div></header>
<div id="list"></div>
<script>
const D=__DATA__, KEY="names_pick_v1";
const st=JSON.parse(localStorage.getItem(KEY)||"{}");
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function val(r){return st[r.m]??(r.pre||r.best)}
function render(){
 document.getElementById("list").innerHTML=D.map((r,k)=>{
  const v=val(r), own=!r.ws.some(w=>w.z===v)&&v!=="看上下文"&&v!=="不进表";
  const cls=v==="看上下文"?"ctx":v==="不进表"?"out":(v!==r.best?"changed":"");
  const tip=r.best!==r.ws[0].z?`<div class="tip">后世书偏向「${esc(r.best)}」，原档译文里最多的是「${esc(r.ws[0].z)}」，请看一眼</div>`:"";
  return `<div class="row ${cls}"><div class="hd">${k+1}. <span class="m">${esc(r.m)}</span><span class="s">${esc(r.type)}，${r.pages} 页${r.dict?"，词典："+esc(r.dict):""}</span></div>`+tip+
   r.ws.map(w=>`<label><input type="radio" name="r${k}" ${v===w.z?"checked":""} onchange="pick(${k},this.value)" value="${esc(w.z)}"> ${esc(w.z)} <span class="c">原档译文 ${w.n} 次（${esc(w.ce)}）；后世：实录 ${w.sl}、清史稿 ${w.qs}</span></label>`+(w.ex?`<div class="ex">${esc(w.ex)}</div>`:"")).join("")+
   `<label><input type="radio" name="r${k}" ${v==="看上下文"?"checked":""} onchange="pick(${k},'看上下文')"> 看上下文（两个都对，不进表）</label>`+
   `<label><input type="radio" name="r${k}" ${v==="不进表"?"checked":""} onchange="pick(${k},'不进表')"> 不进表</label>`+
   `<label><input type="radio" name="r${k}" ${own?"checked":""} onclick="own(${k})"> 自己填：<input type="text" id="t${k}" value="${own?esc(v):""}" onchange="pick(${k},this.value)"></label></div>`}).join("");
 const n=D.filter(r=>val(r)!==r.best).length; document.getElementById("cnt").textContent=`改过默认的 ${n} 个`;
}
function pick(k,v){v=v.trim(); if(!v)return; st[D[k].m]=v; localStorage.setItem(KEY,JSON.stringify(st)); render()}
function own(k){const t=document.getElementById("t"+k); t.focus(); if(t.value)pick(k,t.value)}
function save(){const o={}; D.forEach(r=>o[r.m]=val(r));
 const a=document.createElement("a"); a.href=URL.createObjectURL(new Blob([JSON.stringify(o,null,1)],{type:"application/json"}));
 a.download="names_decided_review.json"; a.click()}
render();
</script></html>
"""

if __name__ == "__main__":
    main()
