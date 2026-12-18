# 提交说明 — 科研数据可视化与出版级图注引擎（Research Data Visualizer v5.0）

## 好任务

科研图表能否有效支撑科学结论，取决于图型是否匹配变量结构、实测零与空组合是否分清、误差线定义与有效样本量是否透明、文字和图例是否零裁切且色盲/灰度双通道可读，以及图上数字能否直接回溯到源表数据行。本 Skill 面向基于本地 `/input/` CSV/TSV/JSON 与只读 SQLite 表的出版级统计出图与溯源审计，明确不虚构缺失数据，也不替代人工审稿或领域实验设计。

## 好作品

采用轻量双脚本架构（`scripts/viz_engine.py` + `scripts/core_guardrails.py`）与两步闭环（`init` 只读表结构画像 → 精修 `viz-spec.json` → `build` 出图审计与 `verify_data_viz.py` 独立复核）：

- **字形实测防裁切与出图后边界审计**：实测主副标题、坐标轴、刻度与图例字形范围，自动换行并动态扩展边距；成图后检查 PNG 边缘非背景墨迹像素、SVG 合法性与文本碰撞，并将 `layout_audit` 写入 `data-provenance-audit.json` 与 `validation.json`。
- **显式误差线与配对有效 `n` 台账**：在 `bar_with_error`/`point_summary`/`line` 支持 `sd`/`se`/`ci95`（精确 Student-t 临界值）/`iqr`/`none`，对 `n=1` 与零离散组安全绘制不报 NaN 并写入 `error_bar_ledger`；2–18 列 WCAG 相关热图输出 `pairwise_n_ledger`，区分缺测不足（`insufficient_n`）与常量列（`constant_variable`）。
- **实测零/空组合分离与双通道无障碍**：保留实测 `0` 计入有效 `n`，空组合标记 `empty_cell`；采用 Okabe-Ito 色板配差异标记/线型/填充纹，导出可编辑 `.svg`、矢量 `.pdf`、300-DPI `.png`、`figure_composite.png`、四联 CVD 审计图与 `plot_repro.py`。

## 好效果

- 已通过离线单元测试（`python3 -B -m unittest discover -s tests -v`）与 6 项对抗护栏消融（`python3 -B benchmarks/run_ablation.py`，覆盖样本量失配、截断纵轴、非法误差线定义、非无障碍色板、缺图注与越界审签声明）。
- 边界与限制：损坏输入文件会如实登记在 `exceptions[]`；无外部字体或图形库时按声明降级并记录告警，绝不篡改源数据或伪造图表数据点。
