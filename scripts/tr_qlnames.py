"""专名按乾隆本统一写法：出挑写法网页、照制作人挑的换字（2026-12-08，做法 Claude 定）。

用法：python scripts/tr_qlnames.py page              出 run/qlnames/pick.html（制作人挑）和 proposals.json
      python scripts/tr_qlnames.py apply 选择.json [--dry]   照网页下载的选择换字
      python scripts/tr_qlnames.py table [--dry]       专名表 dutan 改「都堂」、iogi 改「游擊」，全书跟着换（制作人 2026-12-08 定）
料：ql_names_neon.py 两轮 Neon 结论（verdicts.jsonl 逐组、r2/verdicts.jsonl 逐处）。
换一处 = names 那条的 zh、gloss 那个词的 zh 里同一串字、白话里同一串字。白话里这串字（除去包在别的更长专名里的）出现次数
要和这页报这个写法的专名条数一样才按先后对上去换，对不上的整页不换、列出来；换完检查问题变多的也不换。
原稿存 run/<册>/before_qlnames/，pages.jsonl 追加一行带 "qlnames": true。
"""
import html
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_book as Q  # noqa: E402
import ql_names_neon as N  # noqa: E402

OUT = N.OUT


def proposals():
    vs = {json.loads(ln)["g"]: json.loads(ln) for ln in (OUT / "verdicts.jsonl").read_text(encoding="utf-8").splitlines()}
    r2 = {}
    f2 = OUT / "r2" / "verdicts.jsonl"
    for ln in (f2.read_text(encoding="utf-8").splitlines() if f2.exists() else []):
        x = json.loads(ln)
        r2[(x["b"], x["key"], x["i"], x["zh"])] = x
    rows = defaultdict(lambda: {"occ": [], "why2": Counter()})
    for x in N.groups():
        v = vs[x["g"]]
        assert (v["tok"], v["ql"]) == (x["tok"], x["ql"]), x["g"]
        p, zh = v["pick"], x["zh"]
        frag = p not in ("看上下文", "拿不准") and (len(p) == 1 or max(len(z) for z in zh) >= len(p) + 2 or any("（" in z for z in zh))
        for o in x["occ"]:
            if p == "看上下文" or frag:
                w = r2.get((o["b"], o["key"], o["i"], o["zh"]))
                if not w:
                    continue
                new, why2 = str(w["new"]).strip(), w.get("why", "")
            else:
                new, why2 = p, ""
            if new in ("不动", "拿不准", "") or new == o["zh"]:
                continue
            r = rows[(x["g"], o["zh"], new)]
            r.update(g=x["g"], tok=x["tok"], ql=x["ql"], pick=p, why=v["why"], src=v.get("src", ""), zh=o["zh"], new=new)
            r["occ"].append([o["b"], o["key"], o["i"]])
            r.setdefault("ex", f"{Q.SHOW.get(o['b'], o['b'])} {o['key']}：…{o['bh']}…")
            if why2:
                r["why2"][why2] += 1
    out = []
    for k, r in enumerate(sorted(rows.values(), key=lambda r: (r["g"], -len(r["occ"]))), 1):
        r["id"] = k
        r["why2"] = [w for w, _ in r["why2"].most_common(2)]
        out.append(r)
    return out


def page():
    ps = proposals()
    (OUT / "proposals.json").write_text(json.dumps(ps, ensure_ascii=False, indent=0), encoding="utf-8")
    by = defaultdict(list)
    for r in ps:
        by[r["g"]].append(r)
    e = html.escape
    import tr_run as tr
    blocks = []
    for r in ps:  # 和制作人审过的专名表不一样的，默认不勾，标出来
        t = tr.NAMES.get(r["tok"])
        r["ok"] = not (t and r["new"] != t)
        r["note"] = f"专名表定的是「{t}」" if t and r["new"] != t else ""
    for g, rs in by.items():
        r0 = rs[0]
        head = (f"<h3>第 {g} 组　原档 <code>{e(r0['tok'])}</code>　乾隆本作 <code>{e(r0['ql'])}</code></h3>"
                f"<p class=why>Neon：{e(r0['pick'])}。{e(r0['why'])}<br><span class=src>{e(r0['src'])}</span></p>")
        trs = "".join(
            f"<tr><td><input type=checkbox data-id={r['id']}{' checked' if r['ok'] else ''}></td><td>{e(r['zh'])}</td><td>→ <input class=new data-id={r['id']} "
            f"value=\"{e(r['new'])}\" size=10></td><td>{len(r['occ'])} 处</td><td class=ex>" + (f"<b class=warn>{e(r['note'])}，默认不换</b><br>" if r["note"] else "") + f"{e(r['ex'])}"
            + "".join(f"<br><i>{e(w)}</i>" for w in r["why2"]) + "</td></tr>" for r in rs)
        blocks.append(f"<div class=g>{head}<table>{trs}</table></div>")
    n_occ = sum(len(r["occ"]) for r in ps)
    js = """
const KEY='qlnames_pick_VER';
function save(){const s={};document.querySelectorAll('input[type=checkbox]').forEach(c=>{const id=c.dataset.id;
 s[id]={ok:c.checked,new:document.querySelector('input.new[data-id="'+id+'"]').value.trim()}});localStorage.setItem(KEY,JSON.stringify(s));count();}
function load(){const s=JSON.parse(localStorage.getItem(KEY)||'{}');for(const id in s){const c=document.querySelector('input[type=checkbox][data-id="'+id+'"]');
 if(!c)continue;c.checked=s[id].ok;document.querySelector('input.new[data-id="'+id+'"]').value=s[id].new;}count();}
function count(){const all=document.querySelectorAll('input[type=checkbox]');let n=0;all.forEach(c=>{if(c.checked)n++});
 document.getElementById('cnt').textContent='勾了 '+n+' / '+all.length+' 行';}
function dl(){save();const b=new Blob([localStorage.getItem(KEY)],{type:'application/json'});const a=document.createElement('a');
 a.href=URL.createObjectURL(b);a.download='qlnames_选择.json';a.click();}
document.addEventListener('change',save);document.addEventListener('input',save);window.onload=load;
"""
    doc = ("<!doctype html><meta charset='utf-8'><title>专名按乾隆本统一写法</title><style>"
           "body{font:15px/1.7 'Microsoft YaHei';margin:20px 40px;max-width:1300px}.g{border-top:1px solid #ccc;padding:6px 0}"
           "h3{margin:8px 0 2px;font-size:16px}.why{margin:2px 0 6px;color:#333}.src{color:#888;font-size:13px}"
           ".warn{color:#c00}td{padding:2px 8px;vertical-align:top;white-space:nowrap}.ex{white-space:normal}.ex{color:#555;font-size:13px}code{background:#f3f3f3;padding:0 4px}"
           "#bar{position:sticky;top:0;background:#fffbe6;padding:8px;border:1px solid #e6d690;z-index:9}button{font-size:15px;padding:3px 14px}</style>"
           f"<div id=bar><b>专名按乾隆本统一写法</b>（{len(by)} 组、{len(ps)} 行、{n_occ} 处）　<span id=cnt></span>　"
           "<button onclick=dl()>下载选择</button><br>勾着的行会换成右边框里的写法；不同意就去掉勾，想换别的写法就直接改框里的字。"
           "选择会自动记在浏览器里，关了再开还在。挑完点“下载选择”，把下载的文件告诉 Claude。</div>"
           + "".join(blocks) + "<script>" + js.replace("VER", f"{len(ps)}_{n_occ}") + "</script>")
    (OUT / "pick.html").write_text(doc, encoding="utf-8")
    print(f"{len(by)} 组 {len(ps)} 行 {n_occ} 处 → {OUT / 'pick.html'}")


def spans(text, s):
    return [(m.start(), m.end()) for m in re.finditer(re.escape(s), text)]


def apply(sel_file, dry):
    import tr_run as tr
    ps = {r["id"]: r for r in json.loads((OUT / "proposals.json").read_text(encoding="utf-8"))}
    sel = json.loads(Path(sel_file).read_text(encoding="utf-8"))
    pg = defaultdict(dict)  # (册, 页) → {词号: (旧, 新)}
    for k, s in sel.items():
        r = ps[int(k)]
        if not s.get("ok") or not s.get("new") or s["new"] == r["zh"]:
            continue
        for b, key, i in r["occ"]:
            pg[(b, key)][i] = (r["zh"], s["new"])
    run(pg, dry, "apply")


def table(dry):
    """制作人 2026-12-08 改专名表：dutan 定「都堂」、iogi 定「游擊」（照 Neon），全书跟着换。
    dutan：只换专名报的、白话次数对得上的「巡撫」（白话里的巡撫也有别的词译的）；iogi：「遊擊」只当官名，白话、gloss、names 里全换。"""
    fix = {"dutan": ("巡撫", "都堂"), "iogi": ("遊擊", "游擊")}
    import tr_run as tr
    g = Q.ROOT / "05_translation" / "glossary"
    nm = json.loads((g / "names.json").read_text(encoding="utf-8"))
    al = json.loads((g / "names_alias.json").read_text(encoding="utf-8"))
    for t, (_, w) in fix.items():
        nm[t] = w
    al.pop("dutan", None)
    tr.NAMES.clear()
    tr.NAMES.update(nm)  # 检查照新表判（空跑也一样）
    tr.tk.ALIAS.clear()
    tr.tk.ALIAS.update(al)
    if not dry:
        (g / "names.json").write_text(json.dumps(nm, ensure_ascii=False, indent=2), encoding="utf-8")
        (g / "names_alias.json").write_text(json.dumps(al, ensure_ascii=False, indent=1), encoding="utf-8")
    pg = {}
    for b in Q.books():
        for f in (Q.RUN / b / "out").glob("*.json"):
            text = f.read_text(encoding="utf-8")
            if "巡撫" not in text and "遊擊" not in text:
                continue
            d = json.loads(text)
            gl, todo = d.get("gloss", []), {}
            for n in d.get("names", []):
                i = n.get("i")
                if isinstance(i, int) and 0 <= i < len(gl) and Q.nk(gl[i].get("tok", "")) == "dutan"                         and str(n.get("zh") or "").strip() == "巡撫":
                    todo[i] = ("巡撫", "都堂")
            if todo or "遊擊" in text:
                pg[(b, f.stem)] = todo
    run(pg, dry, "table", glob={"遊擊": "游擊"})


def run(pg, dry, tag, glob=None):
    import tr_run as tr
    glob = glob or {}
    stat, skip, touched = Counter(), [], defaultdict(list)
    for (b, key), todo in pg.items():
        d = Q.RUN / b
        out = d / "out" / f"{key}.json"
        old_text = out.read_text(encoding="utf-8")
        t = json.loads(old_text)
        gl, bh, names = t.get("gloss", []), str(t.get("baihua", "")), t.get("names", [])
        reps, bad = [], []
        for old in sorted({o for o, _ in todo.values()}):
            ents = sorted(n["i"] for n in names if str(n.get("zh") or "").strip() == old and isinstance(n.get("i"), int))
            longer = [str(n.get("zh") or "").strip() for n in names]
            masked = set()
            for L in {x for x in longer if old in x and x != old}:
                for a, z in spans(bh, L):
                    masked |= set(range(a, z))
            sp = [(a, z) for a, z in spans(bh, old) if a not in masked]
            clus = []  # 一个名字跨几个满文词、几条专名报同一个写法（tiyan šui san 都报「天水山」），挨着的算一处
            for i in ents:
                if clus and i - clus[-1][-1] <= 1:
                    clus[-1].append(i)
                else:
                    clus.append([i])
            if len(sp) == len(clus) != len(ents):
                for c in clus:
                    hit = next((todo[i] for i in c if i in todo and todo[i][0] == old), None)
                    if hit:
                        for i in c:
                            todo[i] = hit
                ents = [c[0] for c in clus]
            if len(sp) != len(ents):  # 对不上的这个写法不换，同页别的照换
                skip.append(f"{Q.SHOW.get(b, b)} {key}：「{old}」白话里 {len(sp)} 处、专名报了 {len(ents)} 条，这个写法没换")
                todo = {i: v for i, v in todo.items() if v[0] != old}
                continue
            reps += [(a, z, todo[i][1]) for (a, z), i in zip(sp, ents) if i in todo and todo[i][0] == old]
        reps.sort()
        if any(reps[k][1] > reps[k + 1][0] for k in range(len(reps) - 1)):
            bad.append("要换的几处在白话里重叠")
        if bad:
            skip.append(f"{Q.SHOW.get(b, b)} {key}：" + "；".join(bad))
            continue
        for n in names:
            i = n.get("i")
            if i in todo and str(n.get("zh") or "").strip() == todo[i][0]:
                n["zh"] = todo[i][1]
                z = str(gl[i].get("zh", ""))
                if todo[i][0] in z:
                    gl[i]["zh"] = z.replace(todo[i][0], todo[i][1], 1)
        card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
        of = sum(p["fail"] for p in tr.tk.check(card, json.loads(old_text), tr.GLOSSARY, tr.NAMES)["problems"])
        chars = list(bh)
        for a, z, w in reversed(reps):
            chars[a:z] = list(w)
        t["baihua"] = "".join(chars)
        for o, w in glob.items():
            t["baihua"] = t["baihua"].replace(o, w)
            for x in gl + names:
                if o in str(x.get("zh") or ""):
                    x["zh"] = str(x["zh"]).replace(o, w)
        if json.dumps(t, ensure_ascii=False) == json.dumps(json.loads(old_text), ensure_ascii=False):
            continue
        rep = tr.tk.check(card, t, tr.GLOSSARY, tr.NAMES)
        if sum(p["fail"] for p in rep["problems"]) > of:
            skip.append(f"{Q.SHOW.get(b, b)} {key}：换完检查问题变多")
            continue
        stat["收的页"] += 1
        stat["换的处数"] += len(todo) + sum(old_text.count(o) for o in glob)
        if dry:
            continue
        before = d / "before_qlnames" / f"{key}.json"
        if not before.exists():
            before.parent.mkdir(exist_ok=True)
            before.write_text(old_text, encoding="utf-8")
        out.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
        last = None
        for ln in (d / "pages.jsonl").read_text(encoding="utf-8").splitlines():
            x = json.loads(ln)
            if x["key"] == key:
                last = x
        touched[b].append(json.dumps({**last, "pass": rep["pass"], "problems": rep["problems"],
                                      "wenyan": rep["wenyan_per100"], "qlnames": tag}, ensure_ascii=False))
    for b, lines in touched.items():
        with open(Q.RUN / b / "pages.jsonl", "a", encoding="utf-8") as f:
            f.write(chr(10).join(lines) + chr(10))
        tr.report(b, tr.book_pages(b))
    fn = f"{tag}{'_dry' if dry else ''}.txt"
    with open(OUT / fn, "w", encoding="utf-8") as f:
        f.write(chr(10).join(skip) + chr(10))
    print(("（只数没写）" if dry else "") + "，".join(f"{k} {v}" for k, v in stat.items()) + f"；没换的页 {len(skip)}（列在 run/qlnames/{fn}）")


def reapply(sel_file, keys, dry):
    """重翻过的页再套一遍制作人的选择：重翻后词号变了，按（组，原写法）→ 新写法套；同一组同一原写法对应几种新写法的套不准，列出来不换。
    先跑 ql_book.py align 让这几页的乾隆本对齐跟上新稿。keys：册:页,册:页（册用 run 下的目录名）。"""
    ps = {r["id"]: r for r in json.loads((OUT / "proposals.json").read_text(encoding="utf-8"))}
    sel = json.loads(Path(sel_file).read_text(encoding="utf-8"))
    want = defaultdict(set)
    for k, s in sel.items():
        r = ps[int(k)]
        if s.get("ok") and s.get("new") and s["new"] != r["zh"]:
            want[(r["g"], r["zh"])].add(s["new"])
    todo_keys = {tuple(x.split(":")) for x in keys.split(",")}
    pg, amb = defaultdict(dict), []
    for x in N.groups():
        for o in x["occ"]:
            if (o["b"], o["key"]) not in todo_keys:
                continue
            w = want.get((x["g"], o["zh"]))
            if not w:
                continue
            if len(w) > 1:
                amb.append(f"{Q.SHOW.get(o['b'], o['b'])} {o['key']} 第 {o['i'] + 1} 词「{o['zh']}」：选择里有 {'、'.join(sorted(w))}，套不准")
                continue
            pg[(o["b"], o["key"])][o["i"]] = (o["zh"], next(iter(w)))
    run(pg, dry, "reapply")
    for a in amb:
        print("没套：", a)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if a[:1] == ["page"]:
        page()
    elif a[:1] == ["reapply"] and len(a) >= 3:
        reapply(a[1], a[2], "--dry" in a)
    elif a[:1] == ["table"]:
        table("--dry" in a)
    elif a[:1] == ["apply"] and len(a) >= 2:
        apply(a[1], "--dry" in a)
    else:
        print(__doc__)
