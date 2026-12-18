# 提交说明 — 科研绘图文字修正与中英双语排版（Figure Text Bilingual Fixer v5.0）

## 好任务

科研插图中的文字标签常存在拼写错误、科学符号或上下标遗漏、单位大小写失误（如 `mW`/`MW`、`mg`/`Mg`）以及中英双语转换后换行拥挤、遮挡曲线或误改非目标图形等问题。本 Skill 面向科研位图中的文字标签纠错与中英/双语排版，严格限定在任务与词表给定的准确文字、符号和目标语言版本（`zh` / `en` / `bilingual`）内执行，不自行决定专业术语翻译、不删减科学限定语，也不改动非目标图形结构。

## 好作品

采用极简三步双轨架构（`scripts/label_fix_guard.py` + `scripts/typeset.py` + `scripts/core_guardrails.py`）：

- **第 1 步（`init`）**：盘点 `/input/` 词表、字体规则与契约目标产物，自动发现容器可用 CJK/Latin 字体并输出坐标网格图 `grid_overlay.png` 辅助精准框选与 `protected_boxes` 登记。
- **第 2 步（双轨改图）**：
  - **轨道 A（`composite` / `guard-composite`）**：配合生图/编辑模型处理复杂科研图与纹理底图，通过尺寸配准与框内羽化零漂移回贴，在数学上保证授权框外 `outside_changed_pixels == 0`，输出逐框指标与保护区漂移报告（`composite_report.json`）及含 **3× 放大前后对比条** 的 `audit_sheet.png`；
  - **轨道 B（`typeset.py`）**：针对纯色或已净字底图执行单字体优先确定性精排，原子保护科学单位、指数、统计标注（`10 mA cm⁻²`、`5.0 × 10⁻³ mol L⁻¹`、`p < 0.001`、`95% CI`）不断行，具备单字体 cmap 符号回退、框边中位采样自动底色与 `contrast_p10 >= 3.0` 对比度审计。
- **第 3 步（`build` + `verify`）**：核对词表覆盖（含 `not_in_figure_terms`）、双语两行与删除项规则，清理 `/app/output/` 错语副本与草稿，交付对齐 `output_contract` 的成图、`labels_check.json`、`label_verification.json/.md` 与 `result.json`。

## 好效果

- 已通过离线单元测试（`python3 -B -m unittest discover -s tests -v`）与 10 项对抗护栏消融（`python3 -B benchmarks/run_ablation.py`，覆盖词表失配、缺图、非法语言模式、非目标图形篡改、未核验标签、双语缺行、尺寸漂移回贴与保护区重叠拦截）。
- 边界与限制：轨道 A 依赖运行环境提供的生图/编辑模型能力，轨道 B 对复杂渐变或线条穿过的密集文字底图需配合净字层或转走轨道 A；若输入原图分辨率过低或标签框空间极窄，会在核验报告中如实记录限制。
