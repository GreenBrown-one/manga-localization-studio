# Manga Localization Studio

一个本地优先、面向批量漫画工作流的桌面工具。当前 **0.2.0 / M0-M2** 可以把有字版
`Original` 与无字版 `Clean` 配对、配准，利用两者差异检测文字区域，再通过可替换 OCR
Adapter 识别并人工校对日文。

公开仓库：[GreenBrown-one/manga-localization-studio](https://github.com/GreenBrown-one/manga-localization-studio)

> 当前版本不是完整翻译器。M3-M8 的阅读顺序、上下文、翻译、质量验证、中文排版、渲染与
> 导出尚未实现，也不会在 M2 中伪装成已完成。

## 当前能做什么

- 新建、打开、原子保存 `project.json`；1.0 项目会经显式迁移升级到 schema 2.0。
- 批量载入 Original/Clean，按文件名 → pHash → ORB 特征逐级一对一配对。
- 使用 SIFT（失败时 ORB）、RANSAC 和 Affine/Homography 保存 `Source → Clean` 矩阵。
- 利用已配准的 Original/Clean 差分检测文字，不需要再训练或下载检测模型。
- 为每个文字区域保存永久 ID、Source/Clean bbox、本地 mask、方向、置信度和警告。
- 通过 Manga OCR 识别日文横排、竖排、振假名与多行文本；也可选人工录入 Adapter。
- 可选第二 OCR 交叉检查；结果不一致会进入 `review_required`，不会被自动信任。
- 在图片上叠加检测框，在独立 M2 面板修改文本并“人工确认”；该修改支持撤销/重做。
- 内容指纹缓存避免重复检测/OCR；单页或单区域失败不会中止整卷。
- GUI 与 CLI 使用同一套核心服务，所有状态都保存在人可读 JSON 中。

## Windows 使用方式

### A. 轻量 EXE

在 [Releases](https://github.com/GreenBrown-one/manga-localization-studio/releases) 下载
`MangaLocalizationStudio-Windows-x64.zip`，解压后双击 `MangaLocalizationStudio.exe`。

轻量 EXE 可以直接完成配对、配准、差分检测、mask 保存和人工录入/校对。它不内置
PyTorch、Manga OCR 包和约 400 MB 模型，因此自动日文 OCR 会显示“Adapter 不可用”。这是
为了让普通下载保持可控，不是数据丢失；完整 OCR 请使用方式 B。

### B. 完整 Manga OCR

1. 安装 Python 3.11-3.13（建议使用 [python.org](https://www.python.org/) 版本）。
2. 下载并解压仓库源码。
3. 双击 `install_and_run.bat`。

脚本会建立隔离的 `.venv`，先从 PyTorch 官方 CPU wheel 源安装通用运行时（避免误装数 GB
CUDA 组件），再安装 `.[ocr]`。Manga OCR 首次运行会下载约 400 MB 模型，之后使用本机
缓存；图片和项目文件不会上传到本项目的服务器。需要 NVIDIA GPU 时可按 PyTorch 官方
选择器替换 CPU 安装命令。

## 七步上手

1. 新建项目，把 `project.json` 放在两套图片的共同父文件夹中。
2. 选择 Original（有日文文字）和 Clean（同页无字）文件夹。
3. 点击“自动配对”，人工确认低置信度页面。
4. 点击“配准全部”，复核标为警告的变换。
5. 打开“文字 / M2”，点击“检测全部”。
6. 选择 Manga OCR 或“人工录入”，运行当前区域、当前页或全部 OCR。
7. 逐项检查橙色/红色区域，修改日文后点击“保存并人工确认日文文本”。

检测重跑会用 bbox IoU 对齐旧区域并保留永久 Region ID；没有再次检测到的旧区域会归档，
不会静默删除其文本。重新配对或配准会把下游结果标为需复核。

## 合成样例

`examples/sample-project` 只含程序生成图像，无第三方漫画内容。其 3 页已经配对、配准并
保存竖排检测框与 mask；OCR 故意停在 `review_required`，因此无需模型也能体验校对流程。

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: . .venv/bin/activate
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e ".[ocr]"
manga-localization-studio examples/sample-project/project.json
```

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

# 查看或类型校验后修改参数（可重复 --set）
mls settings my-book/project.json
mls settings my-book/project.json --set detection_diff_threshold=35 \
  --set detection_grouping_gap=22

# 状态摘要和 JSON Schema
mls inspect my-book/project.json
mls schema
```

使用 `--force` 可以显式忽略内容指纹缓存。普通 OCR 重跑不会覆盖
`manual_confirmed` 文本；只有 `--force` 才会这样做。

## 易读、易改的架构

```mermaid
flowchart TD
    UI["GUI / CLI"] --> WF["ProjectWorkflow"]
    WF --> DET["detection.py"]
    WF --> OCR["ocr.py"]
    DET --> CONTRACT["Adapter contracts"]
    OCR --> CONTRACT
    CONTRACT --> BUILTIN["Original/Clean detector"]
    CONTRACT --> MANGA["Manga OCR / other adapters"]
    DET --> JSON["schema 2.0 project.json"]
    OCR --> JSON
```

关键边界：

- `models.py` 只定义版本化、厂商无关数据；Adapter 私有响应不会写进项目核心。
- `adapters/contracts.py` 是检测/OCR 最小接口；`adapters/registry.py` 是唯一内置装配点。
- `detection.py` 负责对齐、缓存、Region ID 协调和 mask 持久化，不包含具体模型。
- `ocr.py` 负责裁剪、缓存、交叉检查、状态和人工保护，不依赖 GUI。
- `gui/m2_panel.py` 只显示/编辑数据；算法更换不需要重写主窗口。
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
- 项目不会覆盖 Original/Clean；M2 不生成最终中文版图片。

问题与建议请通过 GitHub Issues 提交，并用合成图替代受版权保护或私密漫画页。
