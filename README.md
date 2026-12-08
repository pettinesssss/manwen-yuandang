# 台北版《满文原档》转写与白话直译（AI 辅助初稿 v0.1）

这是台北故宫藏《满文原档》（1969 年影印本《旧满洲档》）全部 40 册的**拉丁转写和白话直译初稿**，加上做出它的全套脚本和识图模型。

- 成书：[book/README.md](book/README.md)（40 册，四层对照：定位、原档转写、乾隆本异文、直译）
- 识图模型：Hugging Face [pettine/old-manchu-ocr-r4](https://huggingface.co/pettine/old-manchu-ocr-r4)（Qwen3.5-9B 上的 LoRA，认老满文手写页，出拉丁转写）
- 给 AI 用的接手说明：[AGENTS.md](AGENTS.md)（拿这套流程接着做、改去做别的档案）
- 存档和引用：Zenodo [10.5281/zenodo.24988731](https://doi.org/10.5281/zenodo.24988731)（总是指向最新版；v0.1 这一版是 [10.5281/zenodo.24988732](https://doi.org/10.5281/zenodo.24988732)）

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24988731.svg)](https://doi.org/10.5281/zenodo.24988731)

## 先说清楚

- **这是 AI 做的初稿，没有会满文的学者审过。** 转写由我们自己训的识图模型认出，再和乾隆本逐词对照分档；直译由 Gemini 带着查词卡逐页翻，脚本自动检查。每个词、每页都标了可信度，用之前请看 [book/README.md](book/README.md) 的凡例和 [book/已知问题.md](book/已知问题.md)。
- 不是定本，也不说"第一份"。
- 不附原档图片。读者凭 1969 年版页码、原档册号和叶码自己去核。

## 数字

- 40 册，4949 页：译了 4782 页，其中存疑 23 页；没认出来、没译的 167 页。
- 转写约 49 万词。每个词标一档：S 和广禄本一样（只有荒字、昃字两册）、A 和乾隆本一样、B 和乾隆本不一样但两轮识别一样、C 乾隆本里没有对应、U 拿不准。全书 U 约 9.4%。
- 识图模型在验证集（70 面，出自荒字、昃字两册，字比真原档工整）上的错字率约 8.4%；两轮对照定稿后约 7.9%。真原档没有标准答案，实际错得更多。

## 目录

| 位置 | 是什么 |
| :--- | :--- |
| `book/` | 成书：每册一个 Markdown，附全书时间线、乾隆本异文总表、已知问题 |
| `scripts/` | 全部脚本：切图、做训练数据、识别、和乾隆本对照、定稿、查词卡、翻译、检查、拼书 |
| `02_train/` | 训练脚本和 Colab 流程、各轮结论 |
| `01_data_prep/`、`05_translation/` | 少量进了版本库的配置和词表（专名表、写法表等） |
| `tests/` | 自动测试（`uv run pytest`） |
| `v2_1.md` | 项目实施方案和各段实际结果（中文，最全） |
| `translation_flow.md` | 满译汉流程：查词卡、检查规则、专名表、文风 |
| `handoff/` | 交接记录：每个脚本怎么跑 |

底本数据（扫描页、乾隆本全文、词典、广禄本）不在仓库里，见 AGENTS.md "要自己准备的东西"。

## 致谢和来源

- 乾隆本《满文老档》转写据 Manchu Studies Group 公开的 MANROTO 转写，只在异文对照里引用，没有整份转发。
- 参考了广禄、李学智《清太祖朝老满文原档》（荒字、昃字两册）的转写；该书在版权期，书中转写原文和汉译都没有收进成书，发布前用脚本逐句查过。
- 识图模型的底座是 Qwen3.5-9B（Apache 2.0）。
- 直译由 Google Gemini 生成；专名考证、复查用过 Gemini 别的型号。脚本由 Claude Code 编写。

## 引用

> pettinesssss. 台北版《满文原档》转写与白话直译（AI 辅助初稿）v0.1. Zenodo, 2026. https://doi.org/10.5281/zenodo.24988732

## 许可

- 代码：MIT，见 [LICENSE](LICENSE)。
- 成书（转写和译文）：CC BY 4.0，见 [book/LICENSE](book/LICENSE)。
- 识图模型：Apache 2.0，见 Hugging Face 上的模型说明。

---

## English summary

An AI-assisted Latin transliteration and plain-Chinese literal translation (draft v0.1) of all 40 volumes of the Old Manchu Archives (*Manwen yuandang*, Taipei 1969 facsimile *Jiu Manzhou dang*), together with the full pipeline and the OCR model.

- **Not reviewed by a Manchu specialist.** Every word carries a confidence grade (S/A/B/C/U); see `book/README.md`.
- Transliteration: our own OCR model (LoRA on Qwen3.5-9B, on Hugging Face at `pettine/old-manchu-ocr-r4`) plus word-by-word comparison with the Qianlong-era recension (MANROTO transliteration by the Manchu Studies Group).
- Translation: Google Gemini with per-page dictionary cards, automatically checked.
- No page images are included. Licenses: code MIT, book CC BY 4.0, model Apache 2.0.
- `AGENTS.md` explains how an AI coding agent can rerun or adapt the pipeline to other archives.
- Cite as: pettinesssss, *Old Manchu Archives: AI-assisted transliteration and Chinese translation*, v0.1, Zenodo 2026, https://doi.org/10.5281/zenodo.24988732 (all versions: 10.5281/zenodo.24988731).
