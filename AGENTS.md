# 给 AI 编程助手的说明（AGENTS.md）

这份写给接手这个仓库的 AI 编程助手（Claude Code、Codex、Gemini CLI 等）和用它们的人。目的是两件事：

1. 拿这套流程接着做《满文原档》：重认、重翻、改错、出新版。
2. 改去做别的档案：别的满文文献，或别的"手写档案 → 转写 → 直译"项目。

仓库里的中文文档（`v2_1.md`、`translation_flow.md`、`handoff/满译汉交接.md`）是原项目边做边写的工作记录，最全，也最啰嗦。要查某一步当初为什么这么做、量出来多少，去那里找。这份只讲怎么接手。

## 一、流程总览

一共七段，每段的输入输出都是文件，可以单独重跑。

| 段 | 干什么 | 主要脚本 | 出什么 |
| :--- | :--- | :--- | :--- |
| 0 | 建台账：书上每一页对应 PDF 第几页、哪一册、哪一叶 | `build_manifest.py` | `01_data_prep/manifest.csv` |
| 1 | 切图、校色、空白页和手指检测 | `jmzd_pages.py` | `01_data_prep/pages_clean/`（单页灰度图） |
| 2 | 做训练数据：已有转写的页配图；乾隆本文字渲染成合成页；公开的单词图 | `make_datasets.py`、`synth_pages.py`、`real_words.py`、`ql_train.py` | `01_data_prep/datasets/*.jsonl` |
| 3 | 训识图模型（Colab 上 LoRA），转格式放进本机推理 | `02_train/train_lora.py`、`02_train/colab/*.sh`、`02_train/merge_lora.py`、`02_train/to_lmstudio.sh` | LoRA 存盘、GGUF |
| 4 | 全书识别，和乾隆本对照分 A/B/C 级 | `book_ocr.py`、`book_grade.py`、`ql_index.py`、`ql_align.py`、`ql_fix.py` | 识别稿、分级报告 |
| 5 | 定稿转写：两轮识别稿和乾隆本逐词对照，每个词标 S/A/B/C/U | `final_text.py` | `04_diff_and_qa/verified_translit/` |
| 6 | 直译：查词卡 → 交模型翻 → 脚本检查 → 不过退回一次；专名表统一 | `tr_card.py`、`tr_run.py`、`tr_check.py`、`tr_books.py`、`tr_names*.py`、`tr_qlnames.py` | `05_translation/run/<册>/out/*.json` |
| 7 | 拼书、发布检查、抽检页 | `book_build.py`、`book_check.py`、`book_sample.py`、`book_view.py` | `06_release_md/`（就是这里的 `book/`） |

每个脚本开头的说明写了用法。逐个脚本怎么跑、跑完看什么，见 `handoff/满译汉交接.md` 第三节和 `v2_1.md` 第 10 节。

## 二、要自己准备的东西

仓库里没有底本数据，有的是版权原因，有的是太大。要重跑得自己备齐：

| 东西 | 用在哪 | 说明 |
| :--- | :--- | :--- |
| 1969 台北版《旧满洲档》10 册 PDF | 段 0、1 | 原项目用的是翻拍本，`jmzd_pages.py` 的校色和切页参数照它调的；换别的扫描本要重调 |
| MANROTO 乾隆本《满文老档》转写 | 段 2、4、5、6 | Manchu Studies Group 公开，放 `00_raw_sources/`；引用要注明出处 |
| 已有的人工转写（原项目用广禄、李学智本两册） | 段 2 当训练和验证答案 | 在版权期的书只能本机用，转写和汉译都不能发布 |
| 满汉词典（原项目用《新满汉大词典》扫描本） | 段 6 查词卡 | 只本机用；`xmh_*.py` 是认扫描词典、拆词条的脚本 |
| 满文字体 | 段 2 合成页 | 渲染用，见 `synth_pages.py` |
| Python 3.12+、uv | 全部 | `uv sync` 装依赖；训练另要 torch、transformers、peft |
| 识图模型 | 段 4 | 可以直接用我们发布的 LoRA（见 README），不用重训 |
| 翻译模型的接口 | 段 6 | 原项目用 Gemini（经 Antigravity CLI `agy`）；换别家要改 `tr_run.py` 里调用模型的那一处 |

路径都写在各脚本开头的常量里，相对仓库根目录。

## 三、规矩（原项目定下的，接手请照守）

- **AI 写的译文不冒充定本。** 每个词标转写档次，每页标检查过还是存疑，发布时照实写"AI 辅助初稿"。
- **翻译和写脚本分开。** 原项目里译文只由一家模型（Gemini Hydrogen）出，写脚本、审代码的 AI 不改、不挑译文。改译文的办法是改查词卡、改交代、改专名表，然后让翻译模型重翻；成批照表换字要人同意。理由：一个 AI 既当翻译又当裁判，会偏向自己。
- **审查不让一家模型自己审自己。** 判专名、复查译文用另一家模型。
- **改动不许让检查变差。** 每次批量改译文都跑 `tr_check.py`，不过的页数不许增加；原稿先备份到 `run/<册>/before_*/`，`pages.jsonl` 只追加不改写。
- **版权检查交给脚本。** 发布前跑 `book_check.py`：和在版权期的参考书、词典例句连续 8 个字相同的要报；乾隆本原文只许出现在异文那几段；不发图。报出来的逐条处理到零，确实是独立译出的才列例外表。
- **数字要能复现。** 文档里写的错字率、页数都对应一个脚本和一份输出，改了流程就重量，旧数留着对照。
- **花钱、占显卡的活先跟人说。** 原仓库里的 `.sh` 脚本有一层显卡排队（`gpu_run.py`），是原作者机器上的东西，你的机器上没有就去掉那一层。

## 四、改去做别的档案

按段替换，不用全换：

1. **别的满文档案**：段 3 的模型可以直接拿来认，先在你的材料上量一次错字率（准备二三十页人工转写当答案，用 `val_score.py` 的算法）。字体、纸张差别大就拿你的页再精调一轮（`train_lora.py`，从我们的 LoRA 接着训）。没有乾隆本这样的对照本时，段 4、5 的分级只剩"两轮识别一样不一样"（`final_text.py` 里的 C、U 档）。
2. **别的语言、别的文字**：段 2 的合成页要换字体和文本来源；`manchu_script.py`（拉丁转写转满文字符）换成你的文字；占位符（涂改 `[DEL: ]`、旁补 `[INSERT: ]` 等）可以沿用。
3. **译成别的语言、别的文风**：改 `05_translation/prompt_tr.md`（给翻译模型的交代，文风和红线词在里面）、`translation_flow.md` 第 7 节；`tr_check.py` 里查简繁、查红线词的规则跟着改。
4. **专名表**：`05_translation/glossary/names.json`（定了的写法）、`names_alias.json`（允许的别写）、`gloss_glossary.json`（逐词层的固定译法）。新项目从空表开始，`tr_names.py --all` 汇总译文里出现的专名，人定写法后写进表，再用 `tr_names_swap.py` 照表换。
5. **查词卡**：`tr_card.py` 读词典词条库（`05_translation/xmh/entries.jsonl` 的格式见 `xmh_parse.py`），换词典只要出成同样的格式。

## 五、先跑什么

1. `uv sync`，然后 `uv run pytest`：没有底本数据时，要数据的几条会自动跳过，其余应全过（发布时 187 过、8 跳过）。
2. 读 `v2_1.md` 第 1、4、10 节，`translation_flow.md` 第 4、5、7 节。
3. 有了底本以后，按段从 0 跑起；每段先拿几页试，看输出对了再跑全量。

## 六、坑

- 中文 Windows 上 Python 默认按 GBK 读文件，脚本都按 UTF-8 写的，跑之前设 `PYTHONUTF8=1`。
- 书上页码、PDF 页码、原档叶码三套编号不一样，换算都走 `manifest.csv`；荒字、昃字两册的译文文件名是 PDF 页，不是书上页（`tr_run.book_pages()` 换算）。
- OpenCC 简转繁按词转，同一个字在不同词里会转成不同写法（例：游擊 / 遊擊），比较译文写法时原文和转换后的都要比。
- Qwen3.5 系模型在 PyTorch 里出字很慢（线性注意力层没装快速算法时），全书识别是转成 GGUF 放进 LM Studio 跑的，`book_ocr.py` 走它的本地接口；请求要带 `repeat_penalty: 1.1`，不然容易陷进重复。
