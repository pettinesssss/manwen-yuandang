"""汇总 Hydrogen 报出的专名，核对词典与乾隆本，判定定/存疑/未定并输出专名表（translation_flow.md 5.6）。

用法：python scripts/tr_names.py [--all]（--all 汇总全书 40 册，"定"的写进 run/names_draft.json，不动 glossary/names.json）
输出：
  05_translation/glossary/names.json     只放"定"的专名 {"满文": "汉字"}
  05_translation/run/names_table.csv     专名全表（含广禄本参考列）
  05_translation/run/names_review.html   给制作人看的离线复核页
"""
import csv
import html
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_align as qa  # noqa: E402
import ql_index as qi  # noqa: E402
import tr_card as tc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN_DIR = ROOT / "05_translation" / "run"
G3_PAGES = ROOT / "05_translation" / "guanglu3" / "pages.jsonl"
MANROTO_TSV = ROOT / "04_diff_and_qa" / "qianlong_index" / "manroto_norm.tsv"
NAMES_JSON = ROOT / "05_translation" / "glossary" / "names.json"
NAMES_EXCLUDE = ROOT / "05_translation" / "glossary" / "names_exclude.json"
NAMES_CSV = RUN_DIR / "names_table.csv"
NAMES_HTML = RUN_DIR / "names_review.html"
COLS = ["满文", "判定", "存疑原因", "采用写法", "各写法和次数", "类型", "页数", "词典原样", "词典换拼", "乾隆本原样", "乾隆本换拼", "广禄本写法"]
STATUS_ORDER = {"存疑": 0, "定": 1, "看上下文": 2, "单字": 3, "人工排除": 4, "未定": 5}
NAMES_DECIDED = ROOT / "05_translation" / "glossary" / "names_decided.json"  # 制作人审过的写法 {满文: 汉字 或 "看上下文"}


def load_exclude(path=NAMES_EXCLUDE):
    """读取人工排除清单；文件不存在当空清单。"""
    p = Path(path)
    if not p.exists():
        return set()
    return {tc.norm(w) for w in json.loads(p.read_text(encoding="utf-8"))}


def load_guanglu_map(g3_path=G3_PAGES):
    """读取广禄本三层每页按行摊平后带 m 的词项（同一页以后一行为准）。"""
    pages = {}
    for ln in Path(g3_path).read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        p = json.loads(ln)
        pages[p["key"]] = [w for line in p["lines"] for w in line if "m" in w]
    return pages


def _gl_aligned(gloss, flat):
    if flat is None or len(flat) != len(gloss):
        return False
    return all([t for t, _ in tc.read_page(flat[k]["m"])] == [tc.norm(gloss[k]["tok"])] for k in range(len(flat)))


def collect_names(page_records, g3_flat=None):
    """汇总各页 names：检查 gloss[i]['i']==i，按小写 NFC 满文归并。"""
    by_mnc = {}
    bad_name_i = 0
    bad_gloss_i = 0
    seq = 0
    for page_key, data in page_records:
        gloss = data.get("gloss", [])
        for idx, g in enumerate(gloss):
            if g.get("i") != idx:
                bad_gloss_i += 1
        flat = g3_flat.get(page_key) if g3_flat is not None else None
        aligned = _gl_aligned(gloss, flat)
        for n in data.get("names", []):
            i = n.get("i")
            zh = str(n.get("zh") or "").strip()
            if (
                isinstance(i, bool)
                or not isinstance(i, int)
                or not (0 <= i < len(gloss))
                or gloss[i].get("i") != i
                or not zh
            ):
                bad_name_i += 1
                continue
            tok = tc.norm(gloss[i]["tok"])
            tp = str(n.get("type", "")).strip()
            rec = by_mnc.setdefault(tok, {
                "occ": 0,
                "pages": [],
                "page_set": set(),
                "zh_counts": Counter(),
                "zh_first": {},
                "type_counts": Counter(),
                "gl_counts": Counter(),
            })
            rec["occ"] += 1
            if page_key not in rec["page_set"]:
                rec["page_set"].add(page_key)
                rec["pages"].append(page_key)
            rec["zh_counts"][zh] += 1
            rec["zh_first"].setdefault(zh, seq)
            seq += 1
            if tp:
                rec["type_counts"][tp] += 1
            if aligned:
                gz = str(flat[i].get("z", "")).strip()
                if gz:
                    rec["gl_counts"][gz] += 1
    return by_mnc, bad_name_i, bad_gloss_i


def _dict_hits(ix, w):
    return ix.by_head.get(w) or ix.forms.get(w) or []


def _format_dict(entries):
    head = entries[0]["head"]
    defs = " / ".join(tc.definition(e["senses"][0]) for e in entries if e.get("senses"))
    return f"{head}：{defs}" if defs else head


def lookup_dict(ix, tok):
    """查词典，返回 (原样查到, 换拼法才查到)；原样只查词头和非常式，换拼试 old_forms 和 variants(1/2)。"""
    es = _dict_hits(ix, tok)
    if es:
        return _format_dict(es), ""
    for v in ix.old_forms(tok):
        es = _dict_hits(ix, v)
        if es:
            return "", _format_dict(es)
    for edits in (1, 2):
        for v in ix.variants(tok, edits):
            es = _dict_hits(ix, v)
            if es:
                return "", _format_dict(es)
    return "", ""


def load_qianlong_counts(tsv_path=MANROTO_TSV):
    """统计乾隆本归一稿每个词的出现次数（去掉不确定标记 ?，跳过 [GAP]）。"""
    counts = Counter()
    lines = Path(tsv_path).read_text(encoding="utf-8").splitlines()
    for ln in lines[1:]:
        parts = ln.split("\t")
        if len(parts) < 5 or not parts[4]:
            continue
        for rw in parts[4].split():
            w = rw.rstrip("?")
            if w and w != qi.GAP:
                counts[w] += 1
    return counts


def lookup_qianlong(ql_counts, tok, ql_norm=None):
    """查乾隆本词频，返回 (原样次数, 换拼法等价次数)。"""
    if tok in ql_counts:
        return ql_counts[tok], 0
    if ql_norm is None:
        return 0, sum(cnt for qw, cnt in ql_counts.items() if qa.spell_eq(tok, qw))
    nt = qa.norm_spell(tok)
    lnt = len(nt)
    total = 0
    for qw, cnt, nqw, lnqw in ql_norm:
        # spell_eq 的无损长度下界：仅 ALLOMORPH / +i 差 1 字符，其余要求 lev(na, nb) <= max(3, max_len // 5)
        if abs(len(tok) - len(qw)) > 1 and abs(lnt - lnqw) > max(3, max(lnt, lnqw) // 5):
            continue
        if qa.spell_eq(tok, qw):
            total += cnt
    return 0, total


def build_rows(by_mnc, ix, ql_counts, exclude=None, decided=None):
    """汇总表行数据并按存疑优先、出现次数降序排列。"""
    decided = {tc.norm(k): v for k, v in (decided or {}).items()}
    exclude = {tc.norm(w) for w in exclude} if exclude else set()
    qa.set_lexicon(ix)
    ql_norm = [(qw, cnt, qa.norm_spell(qw), len(qa.norm_spell(qw))) for qw, cnt in ql_counts.items()]
    rows = []
    for tok, rec in by_mnc.items():
        ordered_zhs = sorted(rec["zh_counts"], key=lambda z: (-rec["zh_counts"][z], rec["zh_first"][z]))
        chosen = ordered_zhs[0]
        zh_all = "；".join(f"{z}({rec['zh_counts'][z]})" for z in ordered_zhs)
        tp = "/".join(t for t, _ in rec["type_counts"].most_common())
        dict_exact, dict_respell = lookup_dict(ix, tok)
        ql_exact, ql_respell = lookup_qianlong(ql_counts, tok, ql_norm)
        gl_info = "；".join(f"{z}({c})" for z, c in rec["gl_counts"].most_common())

        reasons = []
        if tok in decided:
            status = {"看上下文": "看上下文", "不进表": "人工排除"}.get(decided[tok], "定")
            chosen = decided[tok] if status == "定" else chosen
        elif tok in exclude:
            status = "人工排除"
        elif len(rec["pages"]) < 3:
            status = "未定"
        else:
            if rec["zh_counts"][chosen] * 5 < rec["occ"] * 4:
                reasons.append("写法不统一")
            if not dict_exact and ql_exact == 0 and not (dict_respell or ql_respell > 0):
                reasons.append("词典和乾隆本都查不到")  # 只换拼法才查到的不再算存疑（制作人 2026-12-07 点头）
            status = "存疑" if reasons else "定"
            if reasons and reasons[0] == "写法不统一" and len(chosen) == 1:
                status = "单字"  # 汉人名字拆成单个词（李、張、毛），没法一个词定一个写法，不进表（2026-12-07）

        rows.append({
            "满文": tok,
            "判定": status,
            "存疑原因": "；".join(reasons),
            "采用写法": chosen,
            "各写法和次数": zh_all,
            "类型": tp,
            "页数": len(rec["pages"]),
            "词典原样": dict_exact,
            "词典换拼": dict_respell,
            "乾隆本原样": ql_exact,
            "乾隆本换拼": ql_respell,
            "广禄本写法": gl_info,
            "_occ": rec["occ"],
            "_pages": rec["pages"],
        })
    rows.sort(key=lambda r: (STATUS_ORDER[r["判定"]], -r["_occ"], r["满文"]))
    return rows


HTML_TEMPLATE = """<!doctype html>
<html lang="zh">
<meta charset="utf-8">
<title>专名表审核</title>
<style>
body { margin: 0; font: 14px/1.5 "Microsoft YaHei", "PingFang SC", sans-serif; background: #fbfaf7; color: #222; }
header { padding: 18px 24px 10px; border-bottom: 1px solid #e3e0d8; background: #fff; }
h1 { font-size: 20px; margin: 0 0 6px; }
.meta { color: #555; font-size: 13px; }
.wrap { padding: 14px 24px 36px; overflow-x: auto; }
table { border-collapse: collapse; width: 100%; background: #fff; font-size: 13px; }
th, td { border: 1px solid #e3e0d8; padding: 6px 8px; text-align: left; vertical-align: top; }
th { background: #f3f1ec; position: sticky; top: 0; cursor: pointer; user-select: none; white-space: nowrap; }
th:hover { background: #e8e4da; }
th .arrow { color: #777; font-size: 11px; margin-left: 4px; }
tr.doubt td { background: #fff3bf; }
td.mnc { font-family: Consolas, "Courier New", monospace; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
</style>
<header>
  <h1>专名表审核（Hydrogen 汇总）</h1>
  <div class="meta">__SUMMARY__。点击表头可按列排序；存疑行已标黄并置顶。</div>
</header>
<div class="wrap">
  <table id="tbl">
    <thead><tr>__HEADERS__</tr></thead>
    <tbody id="tb"></tbody>
  </table>
</div>
<script>
const ROWS = __ROWS__;
const COLS = __COLS__;
const NUM_COLS = new Set(["页数", "乾隆本原样", "乾隆本换拼"]);
let sortCol = null, sortAsc = true;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
function render() {
  document.getElementById("tb").innerHTML = ROWS.map(r => {
    const cls = r["判定"] === "存疑" ? ' class="doubt"' : "";
    const tds = COLS.map(c => {
      if (c === "满文") return `<td class="mnc">${esc(r[c])}</td>`;
      if (c === "页数") return `<td class="num" title="${esc((r._pages || []).join(", "))}">${esc(r[c])}</td>`;
      if (NUM_COLS.has(c)) return `<td class="num">${esc(r[c])}</td>`;
      return `<td>${esc(r[c])}</td>`;
    }).join("");
    return `<tr${cls}>${tds}</tr>`;
  }).join("");
}
document.querySelectorAll("#tbl th").forEach(th => {
  th.addEventListener("click", () => {
    const c = th.dataset.col;
    if (sortCol === c) sortAsc = !sortAsc; else { sortCol = c; sortAsc = true; }
    ROWS.sort((a, b) => {
      const va = a[c], vb = b[c];
      let cmp = NUM_COLS.has(c) ? (Number(va) - Number(vb)) : String(va).localeCompare(String(vb), "zh");
      return sortAsc ? cmp : -cmp;
    });
    document.querySelectorAll("#tbl th .arrow").forEach(el => el.textContent = "");
    th.querySelector(".arrow").textContent = sortAsc ? "▲" : "▼";
    render();
  });
});
render();
</script>
</html>
"""


def write_outputs(rows, names_json=NAMES_JSON, names_csv=NAMES_CSV, names_html=NAMES_HTML):
    """写出 names.json（仅定）、names_table.csv、names_review.html。"""
    fixed = {r["满文"]: r["采用写法"] for r in sorted(rows, key=lambda x: x["满文"]) if r["判定"] == "定"}
    Path(names_json).parent.mkdir(parents=True, exist_ok=True)
    Path(names_json).write_text(json.dumps(fixed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    Path(names_csv).parent.mkdir(parents=True, exist_ok=True)
    with open(names_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    n_total = len(rows)
    n_fixed = sum(1 for r in rows if r["判定"] == "定")
    n_doubt = sum(1 for r in rows if r["判定"] == "存疑")
    n_excluded = sum(1 for r in rows if r["判定"] == "人工排除")
    n_undecided = sum(1 for r in rows if r["判定"] == "未定")
    reason_cnt = Counter(r["存疑原因"] for r in rows if r["判定"] == "存疑")
    reason_text = "，".join(f"{k} {v}" for k, v in reason_cnt.most_common())
    summary = (f"共 {n_total} 个专名：定 {n_fixed} 个，存疑 {n_doubt} 个"
               + (f"（{reason_text}）" if reason_text else "")
               + f"，看上下文 {sum(r['判定'] == '看上下文' for r in rows)} 个，单字 {sum(r['判定'] == '单字' for r in rows)} 个"
               + f"，人工排除 {n_excluded} 个，未定 {n_undecided} 个")
    headers = "".join(f'<th data-col="{html.escape(c)}">{html.escape(c)}<span class="arrow"></span></th>' for c in COLS)
    data = [{c: r[c] for c in COLS} | {"_pages": r.get("_pages", [])} for r in rows]
    dump = lambda x: json.dumps(x, ensure_ascii=False).replace("</", "<\\/")  # noqa: E731
    page = (HTML_TEMPLATE
            .replace("__SUMMARY__", html.escape(summary))
            .replace("__HEADERS__", headers)
            .replace("__ROWS__", dump(data))
            .replace("__COLS__", dump(COLS)))
    Path(names_html).write_text(page, encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    # --all：全书 40 册一起汇总（2026-12-07 加）；names.json 先写成 run/names_draft.json，制作人看过再换进 glossary
    every = "--all" in sys.argv
    books = ["huang", "ze"] + ([r["ce"] for r in csv.DictReader(open(ROOT / "01_data_prep" / "ce_list.csv", encoding="utf-8"))
                                if r["ce"] not in ("荒字", "昃字")] if every else [])
    page_records = []
    for book in books:
        for f in sorted((RUN_DIR / book / "out").glob("*.json")):
            page_records.append((f.stem if book in ("huang", "ze") else f"{book}/{f.stem}", json.loads(f.read_text(encoding="utf-8"))))

    entries = [json.loads(ln) for ln in (tc.XMH / "entries.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    ix = tc.Index(entries, tc.load_suffixes())
    ql_counts = load_qianlong_counts(MANROTO_TSV)
    g3_flat = load_guanglu_map(G3_PAGES)

    exclude = load_exclude(NAMES_EXCLUDE)
    by_mnc, bad_name_i, bad_gloss_i = collect_names(page_records, g3_flat)
    decided = json.loads(NAMES_DECIDED.read_text(encoding="utf-8")) if NAMES_DECIDED.exists() else {}
    rows = build_rows(by_mnc, ix, ql_counts, exclude, decided)
    if every:
        global NAMES_JSON
        NAMES_JSON = RUN_DIR / "names_draft.json"
    write_outputs(rows, names_json=NAMES_JSON)

    n_fixed = sum(1 for r in rows if r["判定"] == "定")
    n_doubt = sum(1 for r in rows if r["判定"] == "存疑")
    n_excluded = sum(1 for r in rows if r["判定"] == "人工排除")
    n_undecided = sum(1 for r in rows if r["判定"] == "未定")
    reasons = Counter(r["存疑原因"] for r in rows if r["判定"] == "存疑")
    print(f"页数: {len(page_records)}, 专名出现次: {sum(r['_occ'] for r in rows)}, bad_name_i: {bad_name_i}, bad_gloss_i: {bad_gloss_i}")
    print(f"专名总数: {len(rows)}, 定: {n_fixed}, 存疑: {n_doubt}, 看上下文: {sum(r['判定'] == '看上下文' for r in rows)}, 单字: {sum(r['判定'] == '单字' for r in rows)}, 人工排除: {n_excluded}, 未定: {n_undecided}, names.json: {n_fixed}, 存疑原因: {dict(reasons)}")
    print(f"写出: {NAMES_JSON}, {NAMES_CSV}, {NAMES_HTML}")


if __name__ == "__main__":
    main()
