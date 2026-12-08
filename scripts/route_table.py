"""把几条路线在验证集上的分数、用时、显存内存并排写成一张表：02_train/路线对比.md。

用法：uv run python scripts/route_table.py
读 03_ocr_outputs/val_bench/<简称>/ 下的 score.json、meta.jsonl、time.json、res.json，
和 02_train/runs/<训练名>/ 下的训练记录。还没跑的那行写"还没跑"。表里只有数，没有原文。
结论那一节写在 02_train/结论.md，原样接在表后面。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VB = ROOT / "03_ocr_outputs/val_bench"
RUNS = ROOT / "02_train/runs"
OUT = ROOT / "02_train/路线对比.md"
FINDINGS = ROOT / "02_train/结论.md"
PASS = 0.12

ROWS = [  # 结果简称, 路线, 模型, (训练名, 训到第几步) 或 None
    ("q27", "不训练（起点）", "Qwen3.8-27B 压缩版", None),
    ("q35a3b", "不训练（起点）", "Qwen3.6-35B-A3B 去审核压缩版", None),
    ("a_base", "路线 A 不训练", "Qwen3.5-9B（转成 Q8 认）", None),
    ("a_lora60", "路线 A 试训", "Qwen3.5-9B + LoRA（转成 Q8 认）", ("a_smoke", 60)),
    ("a_night200", "路线 A 长训", "Qwen3.5-9B + LoRA（转成 Q8 认）", ("a_night", 200)),
    ("a_night400", "路线 A 长训", "Qwen3.5-9B + LoRA（转成 Q8 认）", ("a_night", 400)),
    ("c27_night200", "路线 C 长训", "Qwen3.8-27B + LoRA（Colab G4，完整精度认）", ("c27_night", 200)),
    ("c27_night400", "路线 C 长训", "Qwen3.8-27B + LoRA（Colab G4，完整精度认）", ("c27_night", 400)),
    ("c9_s1", "第二轮 9B：只学合成页", "Qwen3.5-9B + LoRA（Colab G4）", ("c9_s1", None)),
    ("c9_s2_100", "第二轮 9B：再精调真页", "Qwen3.5-9B + LoRA（Colab G4）", ("c9_s2", 100, "c9_s1")),
    ("c9_s2_200", "第二轮 9B：再精调真页", "Qwen3.5-9B + LoRA（Colab G4）", ("c9_s2", 200, "c9_s1")),
    ("c9_s2_200_q8", "第二轮 9B：同上一行，放进本机 LM Studio", "Qwen3.5-9B + LoRA（转成 Q8 认）", ("c9_s2", 200, "c9_s1")),
    ("c27_s1", "第二轮 27B：只学合成页", "Qwen3.8-27B + LoRA（Colab G4）", ("c27_s1", None)),
    ("c27_s2_100", "第二轮 27B：再精调真页", "Qwen3.8-27B + LoRA（Colab G4）", ("c27_s2", 100, "c27_s1")),
    ("c27_s2_200", "第二轮 27B：再精调真页", "Qwen3.8-27B + LoRA（Colab G4）", ("c27_s2", 200, "c27_s1")),
    ("r3_s1", "第三轮 9B：只学新合成页", "Qwen3.5-9B + LoRA（Colab G4）", ("r3_s1", None)),
    ("r3_s2a_200", "第三轮 9B：精调真页，办法同第二轮", "Qwen3.5-9B + LoRA（Colab G4）", ("r3_s2a", 200, "r3_s1")),
    ("r3_s2b_200", "第三轮 9B：精调真页，图随机变形", "Qwen3.5-9B + LoRA（Colab G4）", ("r3_s2b", 200, "r3_s1")),
    ("r3_s2b_400", "第三轮 9B：精调真页，图随机变形", "Qwen3.5-9B + LoRA（Colab G4）", ("r3_s2b", 400, "r3_s1")),
    ("r3_s2b_400_q8", "第三轮 9B：同上一行，放进本机 LM Studio", "Qwen3.5-9B + LoRA（转成 Q8 认）", ("r3_s2b", 400, "r3_s1")),
    ("r4_1", "第四轮 9B：加真原档，过一遍", "Qwen3.5-9B + LoRA（Colab G4）", ("r4", 931)),
    ("r4_2", "第四轮 9B：加真原档，过两遍", "Qwen3.5-9B + LoRA（Colab G4）", ("r4", 1862)),
    ("r4_2_q8", "第四轮 9B：同上一行，放进本机 LM Studio", "Qwen3.5-9B + LoRA（转成 Q8 认）", ("r4", 1862)),
    ("r4c_400", "第四轮对照：只拿广禄本多训", "Qwen3.5-9B + LoRA（Colab G4）", ("r4c", 400)),
    ("r4c_400_q8", "第四轮对照：同上一行，放进本机 LM Studio", "Qwen3.5-9B + LoRA（转成 Q8 认）", ("r4c", 400)),
]
RUN_NAMES = {"a_smoke": "9B 试训（60 步，学习率 1e-4）", "a_night": "9B 长训（400 步，学习率 2e-4，本机）",
             "c27_night": "27B 长训（400 步，学习率 2e-4，Colab G4，训法和 9B 长训一样）",
             "c9_s1": "第二轮 9B 第一步：合成页 6000 张 + 真实单词图 3015 张各过一遍（学习率 2e-4）",
             "c9_s2": "第二轮 9B 第二步：从第一步接着，广禄本 315 面真页（学习率 1e-4）",
             "c27_s1": "第二轮 27B 第一步：同上", "c27_s2": "第二轮 27B 第二步：同上",
             "r3_s1": "第三轮 9B 第一步：新合成页 8000 张 + 真实单词图 3015 张各过一遍（学习率 2e-4）",
             "r3_s2a": "第三轮 9B 第二步甲：办法和第二轮一样，真页 200 步（学习率 1e-4）",
             "r3_s2b": "第三轮 9B 第二步乙：真页每次随机小变形，400 步（学习率 1e-4）",
             "r4": "第四轮 9B：从第三轮最好的存盘接着，照乾隆本造的真原档 2771 面 + 广禄本 317 面三遍，过两遍（学习率 1e-4）",
             "r4c": "第四轮对照：从第三轮最好的存盘接着，只拿广禄本 317 面训 400 步（学习率 1e-4）"}


def jl(p):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def js(p):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def run_dir(run):
    """训练记录在哪：结果包拉回来的在 runs/<名>，没拉回来的只有边训边拉的日志 runs/remote/<名>。"""
    return RUNS / run if (RUNS / run / "train_log.jsonl").exists() else RUNS / "remote" / run


def log_score(key):
    """逐面结果没拉回来的，从 Colab 的日志里取 val_score.py 当时打的那行合计。"""
    for log in sorted((RUNS / "remote").glob("run*.log")):
        m = re.search(rf"val_bench/{key}: 错字率 ([\d.]+)%  去掉占位符 ([\d.]+)%  占位符对上 (\d+)/(\d+)（多出 (\d+)）",
                      log.read_text(encoding="utf-8", errors="replace"))
        if m:
            return float(m[1]) / 100, float(m[2]) / 100, int(m[3]), int(m[4]), int(m[5])


def mins(s):
    return f"{s / 60:.0f} 分钟" if s < 5400 else f"{s / 3600:.1f} 小时"


def train_info(run, upto=None):
    log = jl(run_dir(run) / "train_log.jsonl")
    if not log:
        return None
    by_step = {}
    for m in log:
        by_step[m["step"]] = m  # 续训后同一步会有两条，取后一条
    last = max(by_step) if upto is None else min(upto, max(by_step))
    if upto and max(by_step) < upto:
        return None
    use = {s: m for s, m in by_step.items() if s <= last}
    accum = js(run_dir(run) / "config.json").get("accum", 4)
    return {
        "steps": last, "pages": last * accum, "accum": accum,
        "sec": sum(m["sec"] for m in use.values()),
        "vram": max(m["vram_peak_gb"] for m in use.values()), "ram": max(m.get("ram_gb", 0) for m in use.values()),
        "loss_first": use[min(use)]["loss"], "loss_last": use[last]["loss"],
        "dup": sorted(s for s in use if sum(1 for m in log if m["step"] == s) > 1),
        "log": log, "by_step": by_step, "val": jl(run_dir(run) / "val_log.jsonl"),
    }


def row(key, route, model, train):
    d = VB / key
    sc = js(d / "score.json")
    tr = train_info(*train[:2]) if train else None
    pre = train_info(train[2]) if train and len(train) > 2 else None
    ls = None if sc else log_score(key)
    if ls:
        cer, text, match, gold, extra = ls
        done, sec, note = "—", 0, "模型和逐面结果没拉回来，错字率取自 Colab 日志，等长瞎编和用时算不了"
        if tr:
            done, sec = f"{tr['steps']} 步（{tr['pages']} 面次）", tr["sec"]
            if pre:
                done, sec = f"第一步 {pre['steps']} 步 + 真页 {done}", sec + pre["sec"]
            vl = [m for m in tr["val"] if m["step"] <= tr["steps"]]
            note += f"；验证集损失 {vl[-1]['val_loss']}（第 {vl[-1]['step']} 步量）" if vl else ""
        return (f"| {route} | {model} | {done} | {mins(sec)} | — | **{cer:.1%}**{' ✅' if cer < PASS else ''} | — | {text:.1%} | "
                f"{match}/{gold}，多出 {extra} | {f'训练 {tr["vram"]:.1f} GB' if tr else '—'} | {f'训练 {tr["ram"]:.1f} GB' if tr else '—'} | {note} |")
    if not sc:
        done = f"{tr['steps']} 步（{tr['pages']} 面次）" if tr else ""
        return f"| {route} | {model} | {done} | {mins(tr['sec']) if tr else ''} | | 还没跑 | | | | | | |"
    meta = jl(d / "meta.jsonl")
    t = js(d / "time.json")
    res = js(d / "res.json")
    run_s = t.get("run_seconds") or sum(m["seconds"] for m in meta)
    notes = []
    if res:
        vram = res.get("peak_vram_gb", 0) - (res.get("base_vram_gb") or 0)
        ram = res.get("peak_ram_gb", 0)
    else:
        vram = max((m.get("vram_peak_gb", 0) for m in meta), default=0)
        ram = max((m.get("ram_gb", 0) for m in meta), default=0)
    looped = {m["id"] for m in meta if m.get("finish") == "length" or m.get("hit_limit")}
    if looped:
        rest = [pg for pg in sc["per_page"] if pg["id"] not in looped]
        notes.append(f"{len(looped)} 面陷进重复、写到长度上限" + (
            f"，其余 {len(rest)} 面错字率 {sum(pg['dist'] for pg in rest) / sum(pg['chars'] for pg in rest):.1%}" if rest else ""))
    if any(m.get("reasoning_chars") for m in meta):
        notes.append("关不掉思考，思考部分已去掉")
    if sc.get("missing"):
        notes.append(f"{sc['missing']} 面没出结果，按全错算")
    if tr:
        done = f"{tr['steps']} 步（{tr['pages']} 面次）"
        tsec = mins(tr["sec"])
        if pre:
            done = f"第一步 {pre['steps']} 步 + 真页 {tr['steps']} 步（{tr['pages']} 面次）"
            tsec = mins(tr["sec"] + pre["sec"])
        vstr = f"训练 {tr['vram']:.1f} / 认字 {vram:.1f} GB"
        rstr = f"训练 {tr['ram']:.1f} / 认字 {ram:.1f} GB"
        notes.append(f"训练损失 {tr['loss_first']} → {tr['loss_last']}")
        vl = [m for m in tr["val"] if m["step"] <= tr["steps"]]
        if vl:
            notes.append(f"验证集损失 {vl[-1]['val_loss']}（第 {vl[-1]['step']} 步量）")
    else:
        done, tsec, vstr, rstr = "—", "—", f"{vram:.1f} GB", f"{ram:.1f} GB"
    ph = f"{sc['ph_match']}/{sc['ph_gold']}，多出 {sc['ph_hyp'] - sc['ph_match']}"
    mark = " ✅" if sc["cer"] < PASS else ""
    return (f"| {route} | {model} | {done} | {tsec} | {mins(run_s)}（每面 {run_s / sc['pages']:.0f} 秒） | "
            f"**{sc['cer']:.1%}**{mark} | {matched_cer(d):.1%} | {sc['text_cer']:.1%} | {ph} | {vstr} | {rstr} | {'；'.join(notes)} |")


def shuffle_cer():
    """瞎编参照：每面拿隔开半个验证集的另一面的标准答案当结果打分（Claude 定）。"""
    sys.path.insert(0, str(ROOT / "scripts"))
    import val_score as v
    val = v.load_val()
    d = c = 0
    for i, r in enumerate(val):
        s = v.score_page(r["label"], val[(i + len(val) // 2) % len(val)]["label"])
        d += s["dist"]
        c += s["chars"]
    return d / c


def matched_cer(d):
    """等长瞎编（Claude 定）：每面拿另一面的标准答案，截成和这一面模型输出一样长再打分。
    模型的错字率不比这个低，就说明它写的字和图对不上，只是长度凑得合适。"""
    sys.path.insert(0, str(ROOT / "scripts"))
    import val_score as v
    val = v.load_val()
    dd = c = 0
    for i, r in enumerate(val):
        h = d / f"{r['id']}.txt"
        n = len(v.norm(h.read_text(encoding="utf-8"))) if h.exists() else 0
        s = v.score_page(r["label"], val[(i + len(val) // 2) % len(val)]["label"][:n])
        dd += s["dist"]
        c += s["chars"]
    return dd / c


def run_section(run):
    tr = train_info(run)
    if not tr:
        return []
    out = ["", f"### {RUN_NAMES.get(run, run)}", "",
           f"- 训到第 {tr['steps']} 步，纯训练时间 {mins(tr['sec'])}（不含读模型），一步约 {tr['sec'] / tr['steps']:.0f} 秒。"]
    if tr["dup"]:
        pairs = [f"第 {s} 步 " + " / ".join(str(m["loss"]) for m in tr["log"] if m["step"] == s) for s in tr["dup"]]
        same = all(len({m["loss"] for m in tr["log"] if m["step"] == s}) == 1 for s in tr["dup"])
        out.append(f"- 断点续训：第一段训到第 {max(tr['dup'])} 步故意停下（没存盘），第二段从第 {min(tr['dup']) - 1} 步的存盘接着训。"
                   f"两段都训过的几步，损失前后对照：{'；'.join(pairs)}。"
                   + ("前后四位小数完全一样，说明接着训是从存盘原样接上的，数据顺序和随机数都没乱。" if same
                      else "前后有出入，要查接着训是不是原样接上的。"))
    every = 10 if tr["steps"] <= 100 else 50
    out.append(f"- 每 {every} 步的训练损失：" + "、".join(f"{s}:{m['loss']}" for s, m in sorted(tr["by_step"].items())
                                                    if s % every == 0 or s == 1))
    if tr["val"]:
        out.append("- 验证集损失（70 面，只算不训）：" + "、".join(f"第 {m['step']} 步 {m['val_loss']}" for m in tr["val"]))
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    lines = [
        "# 路线对比：验证集 70 面错字率",
        "",
        "验证集是广禄本两册里按页码整段留出的 70 面（1969 版第 73–88、193–224、371–394、493–520 页），"
        f"标准答案共约 4.9 万字。第一轮过关线：错字率低于 {PASS:.0%}，占位符能正常出。本机的行用 LM Studio 认字，写着 Colab 的行用 PyTorch 完整精度认；指令一字不差，不开思考。",
        "",
        "| 路线 | 模型 | 训了多少 | 训练用时 | 认 70 面用时 | 错字率 | 等长瞎编 | 去掉占位符的错字率 | 占位符（对上/应有，多出） | 显存峰值 | 内存峰值 | 备注 |",
        "| :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- | :--- |",
    ]
    lines += [row(*r) for r in ROWS]
    lines.append(f"| 参照 | 拿验证集里另一面的标准答案当结果（满文写得地道、但和这一面无关） | — | — | — | **{shuffle_cer():.1%}** | | | | | | 整面瞎编能拿的分 |")
    lines += [
        "",
        "**怎么读：**",
        "",
        "- **错字率**：拿识别结果和广禄本标准答案逐字比，要改几个字（多的、少的、错的都算）才能改对，除以标准答案的字数。"
        "越低越好，超过 100% 是因为模型写了一大堆多余的字（比如陷进重复）。",
        "- **等长瞎编**：拿验证集另一面的标准答案，截成和模型这一面的输出一样长，再照样打分。满文写得地道、长度也合适，"
        "只是和这一页无关。**模型的错字率要明显低于这一列，才说明它真在看图认字**；差不多，就是在凭空编、长度凑巧合适。",
        "- **去掉占位符的错字率**：把两边的 `[DEL: …]` 这类记号拿掉、只比文字，看字本身认得怎么样。",
        "- **占位符**：标准答案里有多少个涂改、旁注等记号，模型在同一面出了同一种的有几个；多出的是标准答案里没有、模型自己加的。"
        "固定指令里只教了 `[DEL]`、`[INSERT]` 这种不带字的写法，标准答案里用的是带字的 `[DEL: 原字]`，"
        "不训练的模型基本出不了对的，训练后才学得会。",
        "- **训了多少**：每步喂 4 面，\"面次\"是一共喂过多少面（训练集 315 面，喂过 315 面次算一轮）。",
        "- **显存、内存峰值**：本机 LM Studio 认字的是整块显卡比开跑前多用的显存、LM Studio 几个进程的专用内存合计"
        "（模型文件映射进来的部分不算）；训练和 Colab 上认字的是那个进程自己占的。Colab 的 G4 显卡有 94G 显存。",
        "- 9B 训练用 PyTorch（完整精度），认字时先把训出来的部分合进模型、转成 8 位（Q8_0）放进 LM Studio，"
        "因为 PyTorch 在这台电脑上出字太慢（见结论）。",
        "",
        "## 训练记录",
    ]
    for run in ("a_smoke", "a_night", "c27_night", "c9_s1", "c9_s2", "c27_s1", "c27_s2", "r3_s1", "r3_s2a", "r3_s2b"):
        lines += run_section(run)
    if FINDINGS.exists():
        lines += ["", FINDINGS.read_text(encoding="utf-8").rstrip()]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
