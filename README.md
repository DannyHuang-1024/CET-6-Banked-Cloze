# CET-6 选词填空自动生成与排版系统

这是一个用于批量生成 **英语六级（CET-6）Section A 选词填空** 练习的本地工程。

项目目标：

- 从六级大纲词表中抽取候选词
- 调用大模型生成选词填空题目数据（JSON）
- 将 JSON 渲染为 LaTeX
- 批量编译为 PDF 题目册和答案册

整个流程遵循两个核心原则：

1. **数据与排版解耦**：大模型只负责生成 JSON，不直接生成 LaTeX
2. **原子化存储与断点续传**：每篇文章单独请求、单独落盘，失败不影响其他篇目

---

## 目录结构

```text
english/
├── README.md
├── project.md
├── example.tex
├── resources/
│   └── words.txt
├── generate_data.py
├── render_latex.py
├── compile.py
├── llm_config.example.py
├── dataset/
├── output/
│   ├── questions/
│   └── answers/
├── temp/
└── .venv/
```

说明：

- `resources/words.txt`：六级大纲词表
- `generate_data.py`：生成 JSON 数据
- `render_latex.py`：将 JSON 渲染为 `.tex`
- `compile.py`：批量编译 `.tex` 为 PDF
- `llm_config.example.py`：本地 LLM 配置模板
- `dataset/`：每篇题目的 JSON 数据
- `output/questions/`：题目 `.tex/.pdf`
- `output/answers/`：答案与解析 `.tex/.pdf`

`dataset/`、`output/`、`.venv/`、`temp/`、`llm_config.py` 等本地文件已加入 `.gitignore`。

---

## 环境准备

### 1）Python 环境

建议使用项目内虚拟环境：

```bash
source .venv/bin/activate
```

如需安装依赖：

```bash
uv pip install openai tqdm jinja2
```

---

### 2）LaTeX 环境

本项目使用 `XeLaTeX` 路线，模板依赖：

- `fontspec`
- `xeCJK`
- `setspace`
- `array`
- `enumitem`
- `framed`
- `titlesec`

可以使用 TinyTeX / BasicTeX，而不必安装完整 TeX Live。

若缺包，可按提示安装，例如：

```bash
tlmgr install xecjk ctex fontspec setspace framed enumitem titlesec geometry
```

---

### 3）字体要求

当前模板默认字体：

- 英文字体：`Times New Roman`
- 中文字体：`Songti SC`

其中 `Songti SC` 在 macOS 上通常默认可用。

如果你的系统没有这些字体，可以修改 `render_latex.py` 中的：

```latex
\setmainfont{Times New Roman}
\setCJKmainfont{Songti SC}
```

---

## 配置大模型 API

先复制配置模板：

```bash
cp llm_config.example.py llm_config.py
```

然后编辑 `llm_config.py`：

```python
API_KEY = "你的 API Key"
BASE_URL = "你的 OpenAI 兼容接口地址"
MODEL = "你的模型名"
```

例如：

```python
API_KEY = "sk-xxxx"
BASE_URL = "https://www.fhl.mom/v1"
MODEL = "gpt-5.4"
```

注意：

- `llm_config.py` 是**本地私有配置**，不会被提交到 Git
- 请不要把真实密钥写进公共仓库

---

## 使用流程

### 第一步：生成题目 JSON

```bash
python generate_data.py
```

该脚本会：

- 从词表中按词性抽取 **30 个候选词**
- 交给大模型自行挑选其中 **15 个**（10 个答案词 + 5 个干扰项）
- 生成一篇约 400 词的 CET-6 选词填空文章
- 将结果保存为 `dataset/article_XX.json`

### 当前生成策略

- 每篇文章独立生成
- 每篇最多尝试 **3 次**
- 对以下情况自动重试：
  - 返回 JSON 不合法
  - 校验不通过
  - 超时、限流、网络错误、部分 5xx 错误
- 已成功落盘的文件不会重复生成
- 再次运行脚本时，会自动跳过已有 JSON，实现断点续传

如果一轮之后 `dataset/` 没凑满 50 篇，直接再运行一次即可：

```bash
python generate_data.py
```

---

### 第二步：渲染为 LaTeX

```bash
python render_latex.py
```

该脚本会：

- 读取 `dataset/article_*.json`
- 每 10 篇合并成一个 Unit
- 输出到：
  - `output/questions/Unit_X_Questions.tex`
  - `output/answers/Unit_X_Answers.tex`

---

### 第三步：批量编译 PDF

```bash
python compile.py
```

默认行为：

1. 先运行 `render_latex.py`
2. 再批量编译所有题目与答案 tex 文件

常用命令：

```bash
# 只编译已有 tex，不重新渲染
python compile.py --skip-render

# 只编译题目
python compile.py --section questions

# 只编译答案
python compile.py --section answers

# 只编译某一个 unit
python compile.py --section questions --unit 2

# 指定编译引擎
python compile.py --engine xelatex
python compile.py --engine latexmk
python compile.py --engine tectonic
```

`compile.py` 会自动尝试寻找可用引擎：

1. `latexmk`
2. `xelatex`
3. `tectonic`

---

## 输出结果

生成成功后，主要产物为：

```text
output/questions/Unit_1_Questions.pdf
output/questions/Unit_2_Questions.pdf
...
output/answers/Unit_1_Answers.pdf
output/answers/Unit_2_Answers.pdf
...
```

---

## 常见问题

### 1）返回内容不符合格式怎么办？

脚本当前会对每篇文章做本地校验，例如：

- key 是否完整
- 选项数是否为 15
- 选项词是否都来自候选池
- 答案字母是否重复
- 干扰项是否泄漏到正文中
- `[26]` 到 `[35]` 是否齐全

若失败：

- 当前篇会自动重试最多 3 次
- 仍失败则跳过该编号
- 下次再次运行时会继续补齐

---

### 2）LaTeX 编译失败怎么办？

`compile.py` 已加入错误诊断，会尽量提示：

- 缺少哪个 `.sty` 宏包
- 缺少哪个系统字体
- 首个报错出现在 `.tex` 的哪一行

例如：

- `xeCJK.sty not found` → 安装 `xecjk`
- `The font "Songti SC" cannot be found` → 安装字体或改模板字体名

---

### 3）为什么不用让 LLM 直接输出 LaTeX？

因为这样更容易出现：

- 特殊字符转义错误
- 模板结构漂移
- 输出过长导致格式失控

当前工程让 LLM 只输出 JSON，再由本地 Python 统一渲染 LaTeX，更稳。

---

### 4）为什么是先给 30 个候选词，而不是直接固定 15 个？

固定 15 个词会迫使模型“硬造句子”，容易出现：

- 文章不自然
- 搭配勉强
- 语法错误

现在先给 30 个候选词，让模型自行挑选最适合成文的 15 个，整体质量更高。

---

## 建议的完整命令顺序

```bash
source .venv/bin/activate
cp llm_config.example.py llm_config.py
# 编辑 llm_config.py

python generate_data.py
python generate_data.py   # 如未凑满 50 篇，可继续补跑

python render_latex.py
python compile.py
```

---

## 后续可扩展方向

如果以后要继续增强，这个工程还可以加入：

- 自动记录失败原因到日志文件
- 统计词频覆盖率和题材分布
- 自动导出 Word / HTML 版本
- 自动检查文章长度、难度、句法复杂度
- 自动生成封面、目录和装订页

---

如果你后续还要继续维护这个项目，建议优先把：

- `llm_config.py`
- `generate_data.py`
- `render_latex.py`
- `compile.py`

这四个文件视为核心工作流入口。