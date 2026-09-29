# Manga Localization Studio

一个本地优先、面向批量漫画工作流的桌面工具。当前开发版 **0.3.0** 可以把有字版
`Original` 与无字版 `Clean` 配对、配准，利用两者差异检测文字区域，接着识别日文、
分析画格与气泡、调用本机翻译模型、检查译文、排版并生成中文版预览。

公开仓库：[GreenBrown-one/manga-localization-studio](https://github.com/GreenBrown-one/manga-localization-studio)

> 0.3.0 是待验收的开发版。自动气泡识别、OCR、翻译与排版都可能出错；规则检查只发现
> 部分明显问题，不能证明语义准确。正式导出要求逐条人工确认译文。详细状态见
> [M3–M8 本地预览验收记录](docs/milestones/M3-M8-local-preview.md)。

## 当前能做什么

- 新建、打开、原子保存 `project.json`；1.0、2.0 项目经显式迁移升级到 schema 3.0。
- 批量载入 Original/Clean，按文件名 → pHash → ORB 特征逐级一对一配对。
- 使用 SIFT（失败时 ORB）、RANSAC 和 Affine/Homography 保存 `Source → Clean` 矩阵。
- 利用已配准的 Original/Clean 差分检测文字，不需要再训练或下载检测模型。
- 为每个文字区域保存永久 ID、Source/Clean bbox、本地 mask、方向、置信度和警告。
- 提供可选 Manga OCR Adapter，用于日文识别；也可在 M2 面板手工录入并确认原文。当前九页样张尚未取得经核验的模型权重，自动日文 OCR 未验收。
- 可选第二 OCR 交叉检查；结果不一致会进入 `review_required`，不会被自动信任。
- 在图片上叠加检测框，在独立 M2 面板修改文本并“人工确认”；该修改支持撤销/重做。
- 内容指纹缓存避免重复检测/OCR；单页或单区域失败不会中止整卷。
- GUI 与 CLI 使用同一套核心服务，所有状态都保存在人可读 JSON 中。
- 在 Clean 图上推断分格、气泡和日漫阅读顺序；不确定的关联进入人工复核。
- 将当前页、前文、术语表和已确认角色信息组成有上限的纯文本上下文。
- 通过仅接受 `127.0.0.1` 或 `::1` 的 OpenAI 兼容接口调用本机翻译模型；图片不会发送给翻译模型。
- 对空译文、原文照搬、数字、否定与术语做规则检查，并提供三图对照与可编辑排版。
- 从 Clean 图原子生成独立 PNG；工作预览允许未复核内容，正式导出要求人工确认译文。

## Windows 使用方式

### A. 轻量 EXE

在 [Releases](https://github.com/GreenBrown-one/manga-localization-studio/releases) 下载
`MangaLocalizationStudio-Windows-x64.zip`，解压后双击 `MangaLocalizationStudio.exe`。

该 Release 是已发布的 **0.2.0 / M0–M2**，不包含本开发版的汉化功能。它不内置
PyTorch、Manga OCR 包和约 400 MB 模型；自动日文 OCR 需要方式 B。0.3.0 Windows
安装包尚未构建和验收。

### B. 完整 Manga OCR

1. 安装 Python 3.11-3.13（建议使用 [python.org](https://www.python.org/) 版本）。
2. 下载并解压仓库源码。
3. 双击 `install_and_run.bat`。

脚本会建立隔离的 `.venv`，先从 PyTorch 官方 CPU wheel 源安装通用运行时（避免误装数 GB
CUDA 组件），再安装 `.[ocr]`。Manga OCR 首次运行会下载约 400 MB 模型，之后使用本机
缓存；图片和项目文件不会上传到本项目的服务器。需要 NVIDIA GPU 时可按 PyTorch 官方
选择器替换 CPU 安装命令。

## 本地开发版上手

1. 新建项目，把 `project.json` 放在两套图片的共同父文件夹中。
2. 选择 Original（有日文文字）和 Clean（同页无字）文件夹。
3. 点击“自动配对”，人工确认低置信度页面。
4. 点击“配准全部”，复核标为警告的变换。
5. 打开“文字 / M2”，点击“检测全部”。
6. 在 M2 面板手工录入并确认日文；如已安装 Manga OCR 且模型权重可用，可运行自动 OCR 后逐条校对。
7. 打开“汉化 / M3–M8”，分析结构，检查气泡、区域关联与阅读顺序。
8. 启动本机 OpenAI 兼容文本模型，在“设置本地翻译模型”中填写模型名与回环地址，再翻译。
9. 检查译文、术语和上下文；保存人工确认译文，排版并查看 Original/Clean/Translated 预览。
10. 修正需复核的布局，导出已确认页面或整卷。未确认的自动结果只能用于工作预览。

检测重跑会用 bbox IoU 对齐旧区域并保留永久 Region ID；没有再次检测到的旧区域会归档，
不会静默删除其文本。重新配对或配准会把下游结果标为需复核。

## 一条命令批量处理与续跑

安装开发版后，可用 `mls batch` 为新漫画建立项目，并自动运行配对、配准、差分检测和
结构候选分析。每次运行都会生成 JSON 事件报告与可用 Excel 打开的 UTF-8 CSV 复核清单。
已存在的项目会续跑缓存阶段，不会重新导入图片或覆盖人工校对。

```powershell
mls batch my-book/project.json --name "第一卷" `
  --original my-book/Original --clean my-book/Clean
mls batch my-book/project.json --report-only
```

自动 OCR 和本机翻译必须显式开启，默认单次最多处理各 30 个区域；可用
`--max-ocr-regions` / `--max-translations` 调整。翻译默认只读取**人工确认的日文**，
`--allow-unreviewed-ocr` 才会纳入状态为 `ok` 的自动 OCR 原文。每页失败会写入报告，
其余页面继续；请求的 OCR/翻译不可用或发生失败时命令返回非零码。

```powershell
# 先确认本机 OCR 模型权重已可用，再显式运行；首次 OCR 失败会停止本轮 OCR。
mls batch my-book/project.json --ocr-adapter manga_ocr --max-ocr-regions 30

# 用 mls settings 配好本机模型地址与名称后，翻译已人工确认的日文。
mls batch my-book/project.json --translate --max-translations 30 `
  --preview-dir my-book/previews --export-dir my-book/exports
```

草稿预览可以只包含已排版的部分区域；正式导出只处理整页译文和排版满足复核条件的页面。
报告、预览和导出目录不能与 Original/Clean 目录重叠。当前九页样张的 Manga OCR 权重尚未
完成可信来源校验，先使用 `--report-only` 查看待校对清单，不应批量运行未经验证的 OCR。

复核清单中的 `ocr_draft` 只供参考。逐项核对原图后，把正确日文填入 `confirmed_text`，
并仅在认可的行填 `yes` 到 `approved`；再运行：

```powershell
mls import-text-csv my-book/project.json --csv my-book/reports/已复核.csv
```

导入前会核对原图 SHA-256、区域 ID 与坐标，整张 CSV 先通过检查才写入项目；有修改时先
备份 `project.json`。已人工确认的不同文本不会被批量覆盖。

可选的 PaddleOCR 草稿脚本在独立 Python 3.11 环境运行，不会修改项目：

```powershell
$runtime = Join-Path (Split-Path (Get-Location) -Parent) 'local-paddleocr-runtime'
.\scripts\setup_paddle_ocr.ps1 -RuntimeDir $runtime
$reviewCsv = 'my-book/reports/批处理生成的-review.csv'
$draftCsv = 'my-book/reports/待人工校对.csv'
& (Join-Path $runtime '.venv\Scripts\python.exe') .\scripts\paddle_ocr_review.py `
  $reviewCsv $draftCsv --limit 30
```

它首次使用会从 Paddle 官方主机下载识别模型，并核对本地固定的模型 SHA-256。在真实竖排样张上出现过高置信度误识，
所以其输出始终是草稿；只有经人工修改并批准的 `confirmed_text` 才能导入。

需要快速预览未经确认的 OCR 草稿时，可以让**仅监听本机回环地址**的文本模型生成另一份中文草稿 CSV：

```powershell
$translatedCsv = 'my-book/reports/中文草稿.csv'
.\.venv\Scripts\python.exe .\scripts\translate_review_csv.py `
  $draftCsv $translatedCsv --model qwen3-4b-local --limit 30 --batch-size 5
```

脚本每次最多处理 30 行，只读取包含日文字符的非空 OCR 草稿；下一轮以本轮输出作为输入即可续跑。
它核对 Original 的 SHA-256，不改项目或 `approved` 字段。OCR 错字会直接传给翻译模型，
因此 `translation_draft` 仅用于预览，不是已核准译文；正式流程应先核对日文，再用
`mls batch --translate` 翻译已人工确认的原文。该可选脚本保留在源码仓库，不包含在 wheel 中。

## 合成样例

`examples/sample-project` 只含程序生成图像，无第三方漫画内容。其 3 页已经配对、配准并
保存竖排检测框与 mask；OCR 故意停在 `review_required`，因此无需模型也能体验校对流程。

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: . .venv/bin/activate
python -m pip install -e .
manga-localization-studio gui examples/sample-project/project.json
```

需要自动日文 OCR 时，再按“完整 Manga OCR”部分安装 `.[ocr]` 与模型权重。

## 命令行

```bash
# 查看 Adapter 及安装状态
mls adapters

# 新建、载入、自动配对
mls init my-book/project.json --name "第一卷" \
  --original /path/to/original --clean /path/to/clean --pair

# 配准、检测、OCR 整卷；都可加 --page page_xxx 限定单页
mls register my-book/project.json
mls detect my-book/project.json --detector original_clean_diff
mls ocr my-book/project.json --adapter manga_ocr

# 指定第二 OCR 交叉检查；两个 Adapter 必须不同
mls ocr my-book/project.json --adapter primary_id --cross-check secondary_id

# 查看区域数据或人工确认文本
mls regions my-book/project.json --page page_xxx
mls set-text my-book/project.json --page page_xxx \
  --region page_xxx_region_0001 --text "そんなこと言ってない"

# 结构、翻译、规则检查和排版；可加 --page 限定单页
mls analyze my-book/project.json
mls settings my-book/project.json --set translator_model='"本机服务中的模型名"' \
  --set translator_base_url='"http://127.0.0.1:8080/v1"'
mls translate my-book/project.json
mls validate my-book/project.json
mls layout my-book/project.json

# 未人工复核的工作预览；正式导出需要逐条确认译文和布局状态
mls render my-book/project.json --page page_xxx --output my-book/preview.png --draft
mls set-translation my-book/project.json --page page_xxx \
  --region page_xxx_region_0001 --text "我可没这么说"
mls export my-book/project.json --output-dir my-book/exports

# 查看或类型校验后修改参数（可重复 --set）
mls settings my-book/project.json
mls settings my-book/project.json --set detection_diff_threshold=35 \
  --set detection_grouping_gap=22

# 状态摘要和 JSON Schema
mls inspect my-book/project.json
mls schema
```

使用 `--force` 可以显式忽略内容指纹缓存。普通 OCR 重跑不会覆盖
`manual_confirmed` 日文文本；翻译重跑始终保护人工确认的中文译文。

## 易读、易改的架构

```mermaid
flowchart TD
    UI["GUI / CLI"] --> WF["ProjectWorkflow"]
    WF --> DET["detection.py"]
    WF --> OCR["ocr.py"]
    WF --> STRUCT["structure.py"]
    WF --> TRANS["translation.py"]
    WF --> QA["validation.py"]
    WF --> LAYOUT["layout.py / rendering.py"]
    DET --> CONTRACT["Adapter contracts"]
    OCR --> CONTRACT
    TRANS --> CONTRACT
    CONTRACT --> BUILTIN["Original/Clean detector"]
    CONTRACT --> MANGA["Manga OCR / other adapters"]
    DET --> JSON["schema 3.0 project.json"]
    OCR --> JSON
    STRUCT --> JSON
    TRANS --> JSON
    QA --> JSON
    LAYOUT --> JSON
```

关键边界：

- `models.py` 只定义版本化、厂商无关数据；Adapter 私有响应不会写进项目核心。
- `adapters/contracts.py` 是检测/OCR/翻译接口；`adapters/registry.py` 是唯一内置装配点。
- `detection.py` 负责对齐、缓存、Region ID 协调和 mask 持久化，不包含具体模型。
- `ocr.py` 负责裁剪、缓存、交叉检查、状态和人工保护，不依赖 GUI。
- `gui/m2_panel.py` 只显示/编辑数据；算法更换不需要重写主窗口。
- `gui/localization_panel.py` 负责结构、译文、排版复核和三图预览。
- `migrations.py` 按 schema 版本逐步迁移，不根据应用版本猜测。

新增 OCR Adapter 只需实现：

```python
class MyOCR:
    @property
    def info(self) -> AdapterInfo: ...

    def recognize(self, request: OCRRequest) -> OCRResult: ...
```

然后在注册表中加入 factory；检测 Adapter 同理。详见
[架构文档](docs/architecture.md)与[完整中文开发方案](docs/development-plan.zh-CN.md)。

## 数据与状态

每个区域至少保存：

```json
{
  "id": "page_abcd_region_0001",
  "source_bbox": {"x1": 100, "y1": 200, "x2": 300, "y2": 450},
  "clean_bbox": {"x1": 103, "y1": 202, "x2": 305, "y2": 454},
  "mask_path": "cache/detection/page_abcd/page_abcd_region_0001-<fingerprints>.png",
  "orientation": "vertical",
  "source_text": "そんなこと言ってない",
  "ocr_status": "manual_confirmed"
}
```

OCR 状态为 `pending / ok / warning / review_required / failed / manual_confirmed`。检测、配对、
配准仍使用共享状态 `pending / success / warning / failed / needs_review / manual_confirmed`。

## 开发与验证

```bash
python -m pip install -e ".[dev]"
ruff check src tests scripts benchmarks
pytest
```

Windows 轻量单文件构建：

```powershell
./scripts/build_windows.ps1
```

GitHub Actions 在 Python 3.11-3.13 上测试；`main` 更新时构建 Windows EXE，`v*` 版本会创建
Release。

## 隐私、许可证与边界

- 无遥测、无账号；核心流程不联网。Manga OCR 首次使用会从其上游下载模型。
- 本项目源码采用 [MIT License](LICENSE)。
- 可选 `manga-ocr` 代码和 `kha-white/manga-ocr-base` 模型均标记为 Apache-2.0；本仓库不
  重新分发模型权重。
- `comic-text-detector` 为 GPL-3.0；0.2.0 只做过架构/许可评估，没有复制、链接或分发其
  代码和模型。
- 详细依赖与分发方式见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)。
- 项目不会覆盖 Original/Clean；0.3.0 渲染到独立 PNG，草稿与正式导出有不同复核门槛。

问题与建议请通过 GitHub Issues 提交，并用合成图替代受版权保护或私密漫画页。
