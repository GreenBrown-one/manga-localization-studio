# Manga Localization Studio

一个本地优先、面向批量漫画工作流的桌面工具。公开首版严格完成 **M0 + M1**：把有字版
`Original` 与无字版 `Clean` 自动配对、计算坐标变换，并把结果可靠地保存到
`project.json`。

> 当前版本是可运行的页面配对/图像配准工具，不是已经完成的漫画翻译器。OCR、翻译、
> 质量验证、中文排版和导出属于 M2-M8，尚未实现。

## 当前能做什么

- 新建、打开、保存项目；异常退出后可继续，不必重复已完成工作。
- 一次载入数百张 Original/Clean 图片，支持中文路径与子文件夹。
- 按文件名 → pHash → ORB 视觉特征逐级配对，显示置信度和待复核状态。
- 人工指定 Clean 对应页，并支持撤销/重做。
- 使用 SIFT（失败时 ORB）特征、RANSAC 和 Affine/Homography 估计
  `Original → Clean` 坐标矩阵。
- 保存匹配数、内点数、中位重投影误差和配准矩阵；单页失败不会阻断整卷。
- Original/Clean 双图并排、缩放和平移检查。
- GUI 与命令行使用同一套核心逻辑。

## Windows 最简单用法

### 方式 A：下载已经构建的 EXE

打开仓库的 **Releases**，下载 `MangaLocalizationStudio-Windows-x64.zip`，解压后双击
`MangaLocalizationStudio.exe`。程序没有安装器，不会自动上传图片。Windows 首次运行未签名
的开源 EXE 时可能显示 SmartScreen 提示；可先在 GitHub Actions 中核对构建来源。

### 方式 B：从源码双击启动

安装 Python 3.11-3.13 后，下载并解压仓库，双击 `install_and_run.bat`。脚本会在项目目录
建立独立的 `.venv`、安装依赖并启动软件。

## 五步上手

1. 点击“新建项目”，选择 `project.json` 的保存位置。
2. 选择 `Original`（有日文文字）文件夹。
3. 选择 `Clean`（同页同画面、无字）文件夹。
4. 点击“自动配对”，逐页检查低置信度项；必要时从右侧下拉框人工修正。
5. 点击“配准当前页”或“配准全部”，查看误差后保存。

项目文件只保存路径、状态和矩阵，不会复制或修改原图。建议把 `project.json` 放在两套图片
的共同父文件夹中，这样路径可相对保存，整个文件夹更容易移动。

## 运行样例

仓库内的 `examples/sample-project` 只含程序生成的合成图片，无第三方漫画内容：

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: . .venv/bin/activate
python -m pip install -e .
manga-localization-studio examples/sample-project/project.json
```

## 命令行

```bash
# 新建、载入并自动配对
mls init my-book/project.json --name "第一卷" \
  --original /path/to/original --clean /path/to/clean --pair

# 检查状态
mls inspect my-book/project.json

# 配准全部已配对页面（也可使用 --page page_xxx 只处理一页）
mls register my-book/project.json

# 输出 project.json 的 JSON Schema
mls schema
```

## 开发与验证

```bash
python -m pip install -e ".[dev]"
ruff check src tests scripts
pytest
```

Windows 单文件构建：

```powershell
./scripts/build_windows.ps1
```

GitHub Actions 会在 `main` 更新时测试并构建 Windows EXE；创建 `v*` 标签时自动生成 Release。

## 设计边界

```mermaid
flowchart TD
    A["Original 文件夹"] --> C["页面配对"]
    B["Clean 文件夹"] --> C
    C --> D["SIFT / ORB 特征"]
    D --> E["RANSAC 变换"]
    E --> F["人工复核"]
    F --> G["project.json 持久化"]
```

M0/M1 不接入任何 AI、OCR 或翻译 API。后续模块必须通过 Adapter 接口接入；AI 只能产生
结构化数据，最终图片由确定性 Renderer 生成。详见[完整中文开发方案](docs/development-plan.zh-CN.md)、
[架构文档](docs/architecture.md)和 [M0/M1 验收报告](docs/milestones/M0-M1-acceptance.md)。

## 隐私与许可证

- 无遥测、无账号、无联网调用，图片默认只在本机处理。
- 项目源码采用 [MIT License](LICENSE)。
- Qt/PySide6 等依赖各自保留原许可证；分发 EXE 前请阅读
  [第三方许可证记录](THIRD_PARTY_LICENSES.md)。
- 测试和样例只使用程序生成图像，仓库不包含漫画页、模型权重、字体或数据集。

问题与建议请通过 GitHub Issues 提交，并用合成图替代受版权保护或私密的漫画页。
