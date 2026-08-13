# Manga Localization Studio

## Codex 最终开发工作方案

### 一、项目目标

开发一款**本地优先、桌面化、批量处理漫画的日文→中文本地化工具**。

用户提供两套图片：

```
original/
    001.png
    002.png
    ...

clean/
    001.png
    002.png
    ...

```

其中：

- `original`：带日文文字的漫画
- `clean`：同页、同画面的无字版本

程序自动完成：

```
页面配对
↓
双图配准
↓
漫画文字检测
↓
日文 OCR
↓
分镜 / 气泡 / 阅读顺序分析
↓
建立上下文
↓
翻译
↓
翻译质量验证
↓
异常译文自动复核/重译
↓
映射至无字版
↓
中文智能排版
↓
人工可视化校对
↓
批量导出最终中文版

```

核心原则：

> 利用已有无字版本，不走传统“消字 + AI Inpainting”路线。

---

# 二、项目最终定位

不要做成：

> 一个绑定某个 AI API 的漫画翻译器。

而是做成：

> **Manga Localization Pipeline / Manga Localization Studio**

其中：

```
OCR
Translation
Validation
Layout
Rendering

```

全部独立。

任何模型都必须可以替换。

---

# 三、不可破坏的架构原则

Codex 在整个开发过程中必须遵守以下规则。

### 1. AI 不直接修改图片

AI 只能输出结构化数据：

```
{
  "region_id": "p001_r003",
  "translation": "……"
}

```

最终图片必须由确定性的 Renderer 生成。

---

### 2. 不写死翻译服务

统一：

```
class TranslatorAdapter:
    async def translate(
        self,
        segments,
        context,
        glossary
    ) -> TranslationResult:
        ...

```

至少支持：

```
Sakura / 本地翻译模型
OpenAI-compatible Local API
DeepSeek-compatible API
Generic OpenAI-compatible API
Manual Translation
JSON/TXT Import

```

以后新增模型不得修改核心 Pipeline。

---

### 3. OCR 也必须 Adapter 化

```
class OCRAdapter:
    def recognize(self, image, region):
        ...

```

默认：

```
Manga OCR

```

允许备用 OCR。

---

### 4. 所有处理中间状态永久保存

不得出现：

> 软件关掉以后重新 OCR、重新翻译整卷。

每一步写入：

```
project.json / SQLite

```

---

### 5. 每一个文本区域必须有永久 ID

例如：

```
page_001_region_003

```

ID 一旦生成不可因为重新排版而变化。

---

### 6. 一个区域失败不能导致整卷失败

所有步骤必须支持：

```
success
warning
failed
needs_review
manual_confirmed

```

---

# 四、推荐技术栈

## 语言

```
Python 3.11+

```

## GUI

```
PySide6

```

## 图像

```
OpenCV
Pillow
NumPy

```

## AI

```
PyTorch
Transformers

```

## 数据

MVP：

```
JSON

```

稳定版本：

```
SQLite + JSON export

```

## 打包

Windows：

```
PyInstaller

```

最终目标是用户可以：

```
双击 MangaLocalizationStudio.exe

```

启动。

不要求用户自己打开终端。

---

# 五、项目目录

建议：

```
manga-localization-studio/

├── app/
│   ├── main.py
│   ├── gui/
│   └── controllers/
│
├── core/
│   │
│   ├── project/
│   ├── pairing/
│   ├── registration/
│   ├── detection/
│   ├── ocr/
│   ├── context/
│   ├── translation/
│   ├── validation/
│   ├── layout/
│   └── rendering/
│
├── adapters/
│   ├── ocr/
│   ├── translators/
│   └── detectors/
│
├── models/
├── fonts/
├── cache/
├── tests/
├── benchmarks/
├── examples/
├── scripts/
└── docs/

```

---

# 六、完整数据模型

核心层级：

```
Project
└── Chapter
    └── Page
        ├── Panel
        ├── Bubble
        └── TextRegion

```

TextRegion 建议：

```
{
  "id": "p001_r005",

  "source_bbox": [100, 200, 300, 450],
  "clean_bbox": [103, 202, 305, 454],

  "bubble_id": "p001_b002",
  "panel_id": "p001_panel_001",

  "reading_order": 5,

  "source_text": "そんなこと言ってない",

  "ocr_status": "ok",

  "translation": "我没说过那种话。",

  "translation_status": "validated",

  "speaker_id": null,

  "orientation": "vertical",

  "layout": {
    "orientation": "horizontal",
    "font_size": 42,
    "alignment": "center"
  },

  "warnings": []
}

```

---

# 七、Pipeline

主流程必须实现成明确的状态机：

```
IMPORT
 ↓
PAIR
 ↓
REGISTER
 ↓
DETECT
 ↓
OCR
 ↓
READING_ORDER
 ↓
CONTEXT
 ↓
TRANSLATE
 ↓
VALIDATE
 ↓
POST_EDIT
 ↓
LAYOUT
 ↓
RENDER
 ↓
REVIEW
 ↓
EXPORT

```

任何阶段可以：

```
重新运行当前阶段

```

但不得强制重跑之前所有阶段。

---

# 八、M0 —— 工程骨架

首先只完成基础设施。

实现：

- Python 项目
- PySide6 GUI
- 项目创建
- 项目打开
- 项目保存
- Original 文件夹选择
- Clean 文件夹选择
- 页面列表
- 图片预览
- JSON Schema
- 日志系统
- 错误系统
- Undo/Redo 基础设施

验收：

```
可以新建项目
可以加载几百张图片
可以保存项目
软件关闭后重新打开状态仍然存在

```

### 禁止

M0 不准开始：

```
LLM
OCR
自动翻译
复杂排版

```

---

# 九、M1 —— 双图匹配与图像配准

这是本项目区别于其他漫画翻译器的基础。

## 页面匹配

依次：

```
文件名
↓
图片尺寸/比例
↓
pHash
↓
视觉特征

```

输出匹配置信度。

低置信度：

```
NEEDS_REVIEW

```

GUI 中让用户手动选择对应页面。

---

## 图像 Registration

解决：

- 缩放
- 裁切
- 平移
- 少量旋转
- 扫描误差

建议：

```
SIFT / ORB
↓
feature matching
↓
RANSAC
↓
Affine / Homography
↓
ECC refine

```

必须保存：

```
Source → Clean

```

坐标转换矩阵。

---

## M1 验收

建立测试：

```
原图
原图缩放版
原图裁切版
原图偏移版

```

在这些情况下：

```
source_bbox

```

必须能够正确转换成：

```
clean_bbox

```

记录：

```
median coordinate error

```

---

# 十、M2 —— 漫画文字检测 + OCR

优先使用成熟方案，而不是自己训练 OCR。

建议：

```
comic-text-detector
        ↓
Text Region
        ↓
manga-ocr

```

需要识别：

- 日文横排
- 日文竖排
- 振假名
- 对话框
- 旁白
- 部分拟声词

每个区域保存：

```
bbox
mask
orientation
source_text

```

---

## OCR 不可信原则

不得假定 OCR 正确。

支持：

```
OCR_OK
OCR_WARNING
OCR_REVIEW_REQUIRED

```

必要时允许第二 OCR 进行 cross-check。

---

# 十一、M3 —— 分镜、气泡与阅读顺序

不能简单按照：

```
x / y

```

排序。

日漫默认规则：

```
右 → 左
上 → 下

```

但是必须结合：

```
Panel
Bubble
TextRegion

```

构成结构：

```
Page
├── Panel A
│   ├── Bubble A
│   └── Bubble B
└── Panel B

```

并最终形成：

```
reading_order

```

---

# 十二、M4 —— Translation Context Engine

这是保证漫画翻译质量的第一个核心模块。

绝对禁止：

```
一个气泡
→
翻译一次

```

采用：

```
当前对白
+
当前页面
+
前若干对白
+
故事摘要
+
角色信息
+
人物关系
+
术语表

```

组成 Context Capsule。

---

# 十三、Translation Memory

建立三类记忆。

## 1. Glossary

```
{
  "ミサキ": "美咲",
  "黒騎士": "黑骑士"
}

```

---

## 2. Character Memory

```
{
  "id": "character_01",
  "jp_name": "ミサキ",
  "zh_name": "美咲",
  "gender": {
    "value": "female",
    "status": "confirmed"
  },
  "speech_style": "casual"
}

```

状态：

```
confirmed
inferred
unknown

```

AI 推测不得自动转为 confirmed。

---

## 3. Story Memory

不要存所有历史对白。

存：

```
recent_dialogue
chapter_summary
important_events
relationships

```

防止 Context 无限膨胀。

---

# 十四、M5 —— Translation Engine

## 默认推荐

第一优先支持：

```
本地日→中 ACGN 专用翻译器

```

例如 Sakura 系列 Adapter。

原因：

- 日→中
- ACGN 场景
- 可本地运行
- 不依赖任何单一云端内容处理政策

同时必须支持：

```
其他本地模型
DeepSeek-compatible
OpenAI-compatible
Manual
File Import

```

---

# 十五、关于内容限制

软件不得试图破解任何云服务的安全机制。

正确处理方式：

```
某 Cloud Translator 无法处理
            ↓
标记 TRANSLATION_FAILED
            ↓
切换用户配置的 fallback translator

```

Fallback 可以是：

```
Local Translator
Manual Import

```

这样项目本身不依赖某一家云模型。

---

# 十六、输入给翻译模型的结构

推荐一次翻译多个 region：

```
{
  "context": {
    "characters": [],
    "glossary": {},
    "previous_dialogue": [],
    "chapter_summary": ""
  },

  "segments": [
    {
      "id": "p001_r001",
      "source": "..."
    },
    {
      "id": "p001_r002",
      "source": "..."
    }
  ]
}

```

输出只能：

```
{
  "translations": [
    {
      "id": "p001_r001",
      "text": "..."
    }
  ]
}

```

使用：

```
Pydantic / JSON Schema

```

强制验证。

---

# 十七、M6 —— Fidelity Validator

这是整个项目最重要的模块之一。

基本原则：

> AI 翻完不代表完成。

流程：

```
Translation
     ↓
Structural QA
     ↓
Rule-based QA
     ↓
Translation QE
     ↓
PASS / REVIEW

```

---

# 十八、Structural QA

必须检查：

### ID 数量

原文：

```
17 regions

```

译文必须：

```
17 regions

```

否则：

```
FAIL

```

### 检查：

- 缺失 ID
- 多余 ID
- 重复 ID
- 空译文
- 输出截断
- 原文未经翻译直接复制
- 异常拒绝信息

---

# 十九、Source Protection

翻译前提取并保护：

- 数字
- 时间
- 百分比
- 型号
- 人名
- 特殊符号
- 代码
- 固定术语

必要时转换：

```
20:30
↓
<TIME_1>

```

翻译完成再恢复。

---

# 二十、规则层 QA

重点检查：

### 专有名词

Glossary 不一致：

```
TERM_MISMATCH

```

### 数字

```
NUMBER_MISMATCH

```

### 否定关系

尤其日语：

```
ない
なかった
じゃない
できない

```

如果译文疑似丢失否定：

```
NEGATION_WARNING

```

### 人物代词

角色已经确认：

```
female

```

却出现明显：

```
他

```

则：

```
CHARACTER_WARNING

```

---

# 二十一、XCOMET / Translation QE

增加一个独立：

```
QualityEstimatorAdapter

```

优先实现：

```
COMET / XCOMET compatible backend

```

输入：

```
Japanese Source
+
Chinese Translation

```

输出：

```
overall score
error spans
severity

```

不得将模型输出分数描述为绝对真实概率。

只用于：

```
排序
筛查
触发复核

```

---

# 二十二、Selective Post-Editing

不要所有对白都二次翻译。

正常路径：

```
Translator
↓
Structural PASS
↓
QE PASS
↓
ACCEPT

```

异常路径：

```
Translator A
↓
Validation WARNING
↓
Post Editor
↓
Translation B

```

---

# 二十三、Pairwise Verification

不能直接相信 B。

必须比较：

```
Translation A
vs
Translation B

```

Verifier 只回答：

```
哪一个更忠于原文？
哪里发生改变？
是否修复了原有问题？
是否引入新错误？

```

只有 B 确实改善：

```
A → B

```

否则保留 A。

无法判断：

```
HUMAN_REVIEW

```

这部分参考：

```
MQM / APE / Translation Post-Editing

```

的工程思想。

---

# 二十四、翻译质量状态

每个 Region 使用：

```
PENDING
TRANSLATED
VALIDATED
WARNING
POST_EDITED
REVIEW_REQUIRED
MANUAL_CONFIRMED
FAILED

```

禁止只用：

```
translated=true

```

---

# 二十五、M7 —— Bubble-aware Layout Engine

位置不能简单使用原日文 bbox。

正确结构：

```
TextRegion
     ↓
Bubble Association
     ↓
Bubble Polygon
     ↓
Safe Text Area

```

中文字应该尽可能使用：

```
整个气泡内部

```

而不是原日本文字占据的小区域。

---

# 二十六、Bubble Geometry

每个气泡：

```
{
  "bubble_id": "p001_b003",
  "polygon": [],
  "safe_polygon": [],
  "center": [0, 0],
  "type": "speech"
}

```

通过 polygon erosion 获得：

```
safe_polygon

```

避免文字碰到气泡边缘。

---

# 二十七、中文排版算法

输入：

```
translation
bubble geometry
font
orientation

```

进行：

```
Semantic line breaking
↓
Font fitting
↓
Center optimization
↓
Overflow check

```

字号搜索使用：

```
Binary Search

```

而非线性逐号尝试。

---

# 二十八、布局评分

候选布局计算：

```
LayoutScore =
overflow
+ edge collision
+ line imbalance
+ tiny font
+ orphan character
+ bad visual center

```

选择最低评分布局。

---

# 二十九、中文语义换行

禁止简单：

```
每 8 个字换行

```

应考虑：

```
标点
词组
短语
语义边界
上下行长度
气泡形状

```

例如：

```
我今天真的
非常非常高兴

```

优于：

```
我今天真的非
常非常高兴

```

---

# 三十、横排与竖排

提供：

```
AUTO
HORIZONTAL
VERTICAL

```

AUTO 根据：

```
bubble aspect ratio
original orientation
translation length

```

选择。

---

# 三十一、拟声词

第一版不要追求完全自动。

例如：

```
ドン
バン
ゴゴゴ

```

需要：

- 透视
- 旋转
- 描边
- 艺术字体
- 变形

MVP：

```
检测
↓
OCR
↓
翻译建议
↓
人工放置

```

后期再做 SFX Renderer。

---

# 三十二、M8 —— 可视化 Editor

最终产品能不能真正使用，很大程度取决于 Editor。

界面：

```
┌─────────┬────────────────────┬──────────────┐
│ Page    │                    │ Text Region  │
│ List    │      Canvas        │ Editor       │
│         │                    │              │
│ 001 ✓   │                    │ Japanese     │
│ 002 ⚠   │                    │ XXXXX        │
│ 003 ✓   │                    │              │
│         │                    │ Chinese      │
│         │                    │ XXXXX        │
└─────────┴────────────────────┴──────────────┘

```

---

## Canvas 必须支持

- Zoom
- Pan
- 点击文本区域
- 拖动文本
- Resize
- 旋转
- 横竖排切换
- 字号
- 字体
- 行距
- 字距
- 对齐
- 描边
- Undo
- Redo

---

# 三十三、三图快速对照

必须支持：

```
Original
Clean
Translated Preview

```

一键切换。

最好支持：

```
Original / Translation

```

左右并排。

用于快速检查：

```
OCR
Translation
Position
Layout

```

---

# 三十四、批处理

用户应该能够：

```
选择整卷
↓
Analyze
↓
OCR
↓
Translate
↓
Validate
↓
Render

```

同时：

```
失败 3 页

```

不能阻止剩余：

```
197 页

```

继续运行。

---

# 三十五、暂停与恢复

所有长任务支持：

```
Pause
Resume
Cancel
Retry Failed

```

重启软件以后仍然可以：

```
Resume

```

---

# 三十六、Cache

OCR：

```
image hash
+
region hash
+
OCR version

```

Translation：

```
source
+
context hash
+
glossary hash
+
translator
+
model
+
prompt version

```

相同输入：

```
直接使用 cache

```

不得再次消耗 API 或本地计算。

---

# 三十七、模式

提供三档。

## Fast

```
Single OCR
Single Translation
Rule QA

```

## Balanced

默认：

```
Single OCR
Context Translation
Rule QA
Translation QE

```

## Quality

```
OCR cross-check
Context Translation
QE
Selective Post Edit
Pairwise Verification

```

注意：

Quality 模式仍然不是“所有内容跑两个翻译模型”。

只对异常内容增加计算。

---

# 三十八、Benchmark

建立：

```
benchmarks/

```

至少包括：

## OCR Benchmark

- 横排
- 竖排
- 振假名
- 小字
- 深色背景
- 艺术字

## Translation Benchmark

人工保存一批确认正确的：

```
Japanese
Context
Reference Chinese

```

测试：

- 漏译
- 误译
- 否定翻转
- 人物混乱
- 名称漂移
- 语气变化

## Registration Benchmark

- resize
- crop
- shift
- slight rotate

## Layout Benchmark

- 长中文
- 小气泡
- 圆形气泡
- 竖长气泡
- 不规则气泡

---

# 三十九、关键指标

程序必须记录真实使用数据。

## OCR

```
OCR correction rate
missing region rate

```

## Translation

```
manual correction rate
omission rate
term inconsistency
meaning reversal warnings
post-edit rate

```

## Layout

```
overflow rate
manual resize rate
manual reposition rate

```

## Registration

```
coordinate error
manual pairing rate

```

---

# 四十、优先借鉴的项目

研究它们，但不要无脑拼接代码。

### manga-ocr

用于：

```
Japanese Manga OCR

```

### comic-text-detector

用于：

```
Text Detection
Text Segmentation

```

### BallonsTranslator

学习：

```
GUI
Editor
Plugin architecture
Manga workflow

```

### manga-image-translator

学习：

```
Pipeline
Translation adapters
Rendering ideas

```

本项目：

```
删除 Inpainting 主流程

```

### GalTransl

重点学习：

```
Dictionary
Context
Character information
Translation memory

```

### SakuraLLM / OpenSakura

重点：

```
Japanese → Chinese ACGN translation

```

### COMET / XCOMET

重点：

```
Translation Quality Estimation
Error span detection

```

### MQM / APE 项目

重点：

```
Error detection
Selective post-editing
Pairwise verification

```

### MAGI

后期参考：

```
Panel
Character
Speaker-text association
Reading order

```

---

# 四十一、许可证原则

任何第三方：

```
source code
model weights
fonts
datasets

```

接入前必须生成：

```
THIRD_PARTY_LICENSES.md

```

记录：

```
project
version
license
used as dependency / copied code / model
commercial restrictions

```

尤其不要因为项目在 GitHub 上就默认：

```
可随意复制 / 可商用

```

---

# 四十二、开发顺序

Codex 必须严格按照：

```
M0
↓
M1
↓
M2
↓
M3
↓
M4
↓
M5
↓
M6
↓
M7
↓
M8

```

推进。

每个 Milestone：

```
实现
↓
单元测试
↓
Integration Test
↓
真实样例测试
↓
记录结果
↓
PASS

```

才能进入下一阶段。

---

# 四十三、Codex 每阶段必须输出

完成一个 Milestone 后给出：

```
1. 完成了什么
2. 修改了哪些文件
3. 运行了哪些测试
4. 测试结果
5. 当前已知问题
6. 是否达到本阶段验收标准
7. 下一阶段准备做什么

```

不得只回复：

```
Done.

```

---

# 四十四、禁止行为

Codex 不得：

1. 一次性实现整个项目。
2. 为了演示而硬编码测试数据。
3. 把翻译器绑定单一厂商。
4. 把 OCR 写死。
5. 让 LLM 直接修改图片。
6. 用 Inpainting 替代 Clean 图片。
7. 自动相信 OCR。
8. 自动相信翻译。
9. 自动相信 AI 推断的角色身份。
10. 因单页失败终止整卷。
11. 每次修改译文重新调用 OCR。
12. 每次修改排版重新调用翻译模型。
13. 无 Schema Validation 接受 LLM JSON。
14. 无许可证检查复制 GitHub 项目代码。
15. 为赶进度跳过测试。

---

# 四十五、第一轮现在立即执行的任务

**现在只实施 M0 + M1。**

具体任务：

```
1. 创建完整 Python project scaffold
2. 建立 PySide6 GUI
3. 建立 Project / Page 数据模型
4. 实现 Original folder loader
5. 实现 Clean folder loader
6. 实现 filename pairing
7. 实现 pHash pairing
8. 实现 feature matching fallback
9. 实现 SIFT/ORB registration
10. 实现 RANSAC transform
11. 保存 registration matrix
12. 实现 Original/Clean 对照预览
13. 显示 pairing confidence
14. 支持用户人工修正配对
15. project.json persistence
16. Undo/Redo 基础设施
17. 单元测试
18. integration tests
19. 创建 sample project
20. 编写 M0/M1 验收报告

```

完成以后：

**停止继续开发。**

先向用户汇报 M0/M1 的实际测试情况。

只有测试通过，再进入：

```
M2：文字检测 + Manga OCR

```

---

# 四十六、MVP 完成标准

当 M0–M8 全部完成时，一个真实用户应该能做到：

```
新建项目
↓
放入有字图
↓
放入无字图
↓
点击 Analyze
↓
点击 OCR
↓
检查少数 OCR 异常
↓
选择 Translator
↓
点击 Translate
↓
系统自动找出高风险译文
↓
用户只处理少数异常
↓
点击 Layout
↓
快速检查页面
↓
Export

```

目标不是：

> 100% 无需人工。

而是：

> **把人工工作集中到真正存在风险的少数区域。**

---

# 四十七、项目最终质量原则

本项目需要贯彻四句话：

### OCR 可能错。

所以：

```
OCR Validation

```

### 翻译模型可能错。

所以：

```
Fidelity Validation

```

### 自动排版可能不好看。

所以：

```
Visual Editor

```

### AI 推断可能不可靠。

所以：

```
Human Override

```

最终项目核心应该是：

```
Automation
+
Validation
+
Human Override

```

而不是：

```
AI
↓
默认正确

```

---

# 四十八、最终架构总结

```
        ORIGINAL                 CLEAN
            │                      │
            └──── Pair/Register ───┘
                     │
                     ▼
            Manga Structure
         Panel/Bubble/Text
                     │
                     ▼
                  OCR
                     │
                     ▼
              Reading Order
                     │
                     ▼
              Context Engine
          ┌──────────┼──────────┐
          │          │          │
       Glossary   Character   Story
          │          │          │
          └──────────┼──────────┘
                     ▼
             Translator Adapter
                     │
                     ▼
            Fidelity Validator
          ┌──────────┼──────────┐
          │          │          │
      Structural   Rules    XCOMET/QE
          │          │          │
          └──────────┼──────────┘
                     ▼
                 PASS?
              ┌──────┴──────┐
             YES            NO
              │              │
              │       Selective Post Edit
              │              │
              │       Pairwise Verify
              │              │
              └──────┬───────┘
                     ▼
              Final Translation
                     │
                     ▼
               Bubble Layout
                     │
                     ▼
             Deterministic Render
                     │
                     ▼
               Visual Editor
                     │
                     ▼
                  EXPORT

```

---

# 给 Codex 的最终指令

请把本方案作为项目的架构约束，而不是建议清单。

首先检查当前工作目录是否已经存在同名项目或已有实现。

如果已有代码：

```
先审计现有代码
→ 保留可复用部分
→ 不重复造轮子

```

如果没有：

```
从零创建项目

```

现在只完成：

# M0 + M1

不要提前实现 M2–M8。

优先：

```
正确性
可测试性
模块边界
可恢复性
长期维护

```

高于：

```
短期 Demo 效果

```

所有重要设计决定记录：

```
docs/architecture.md

```

所有第三方依赖记录：

```
THIRD_PARTY_LICENSES.md

```

所有验收结果记录：

```
docs/milestones/

```

完成 M0/M1 后运行完整测试，并向用户提交验收报告后停止。