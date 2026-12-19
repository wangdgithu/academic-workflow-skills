---
name: statistical-analysis-interpreter
description: >-
  Deterministic scientific statistical analysis & interpretation engine for
  CSV/TSV/JSON and read-only SQLite inputs. Automates integer group-code detection,
  assumption diagnostics (Shapiro-Wilk, Levene, Breusch-Pagan, Cook's D, AIC/BIC,
  HC3-vs-OLS flip), shift-invariant two/multi-group tests (Welch, MWU, Kruskal-Wallis
  + Dunn/Holm), paired sign Clopper-Pearson CI, 2x2 Newcombe RD & Woolf/Haldane OR CI,
  consistent 95pct CIs, LOO sensitivity, and clean Markdown + output_contract reporting.
license: MIT
metadata:
  version: "7.0.0"
  compatibility: "Python 3.9+ standard library with sqlite3; optional NumPy and SciPy"
---

# 科研统计分析与结果解读引擎（v7.0.0）

先明确**独立观测单位**、主要结局、对照方向、研究设计（随机实验 vs 观察性数据）与可解释边界，将每条结论绑定至可复现的 `analysis_id`、原始分母及效应量 95% CI。

## 一、标准 3 步闭环（`init` → 填写规格 → `build` → `verify`）

保持 `/input` 与程序目录只读，独立设置工作与输出目录（预算 64 req / 900s）：
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"; CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"; OUT="${OUT:-/app/output}"
ENGINE="$SKILL_DIR/scripts/stats_engine.py"; SPEC="$WORK/stats-spec.json"
python3 -B "$ENGINE" init --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
cp "$WORK/stats-spec.starter.json" "$SPEC"
```
核对 `$CASE`（`case_id`、`output_contract.required_files`/`required_fields`、`status` 枚举）、`$WORK/corpus-digest.md`、`$WORK/data-profile.json` 与 `$WORK/inputs-inventory.csv`；`init` 自动识别低基数整数分组码（如 `class`/`cultivar`/`arm`/`stage`）避免误作连续 `y_col`。

## 二、前提检验决策树、效应区间与解读护栏

1. **两组与多组**：`two_group_comparison` 先检 Shapiro-Wilk 与中位数 Levene，近似正态首选 **Welch $t$**、偏态/小样本首选精确 DP **MWU**（共享 Decimal 枢轴中心化防 $10^{11}$–$4\times 10^{15}$ 平移失真，输出均值/中位数差 95% CI、Hedges' $g$ 与 `sensitivity_iqr: true`）；`multi_group_comparison` 自动运行 ANOVA / Welch ANOVA（$\eta^2$ 95% CI）与 Kruskal-Wallis（$\varepsilon^2$ 95% CI），附 Holm 两两事后表（Welch、MWU 及 **Dunn `p_dunn_holm`**）。
2. **配对、分类与回归**：`paired_t`/`paired_sign` 支持宽表（`x_col`/`y_col`）与长表（`pair_id`/`condition_col`/`before_level`/`after_level`），精确 Decimal 差分并报非平局 `n_nonzero` 及 Clopper-Pearson 95% CI；2×2 `categorical_chi2`/`binary_comparison`/`proportion_test` 报 Fisher 精确检验、**Newcombe-Wilson RD 95% CI**、**Woolf/Haldane OR 95% CI** 与 RR 95% CI（R×C 报 Cramér $V$ 95% CI）；`correlation` 双报 Pearson/Spearman CI；`ols_regression` 报 $R^2$ 95% CI、**Adj $R^2$/RMSE/AIC/BIC**、**Cook's $D > 4/n$ 强影响点剔除复算 (`sensitivity_without_influential`)**、**Ramsey RESET-2 非线性检验**、VIF、Breusch-Pagan、残差正态性及 **HC3 95% CI 与 OLS 显著性翻转检查**。
3. **多重比较、去重/留一敏感性与七维审计**：按 `family_id` 同步输出 **Holm (`p_value_holm`)** 与 **BH (`p_value_bh`)**；源表含精确重复行时自动输出 `sensitivity_deduplicated` 并列对照；$n \le 200$ 自动跑非阻断 `leave_one_out_sensitivity`；自动记录 SQLite `PRAGMA` 字段类型、单位声明与运行环境/随机种子复现信息（七维质检表）。观察性数据严禁“证明/直接导致”等因果断语；区分统计显著与实际意义（可配 `practical_threshold`）。

## 三、最小可执行规格（`$SPEC`）

基于 starter 精修（切勿猜字段名）：
```json
{
  "case_id": "<exact case_id from case.json>",
  "study_design": "observational_dataset",
  "dataset_provenance_notes": "Source table scope, observation unit, and measurement window.",
  "cleaning_rules": [{"rule_id": "R1", "target": "data.csv", "policy": "Complete-case per analysis; retain measured rows with IQR and LOO sensitivity."}],
  "analyses": [
    {"analysis_id": "D1", "analysis_type": "descriptive", "source_rel": "data.csv", "y_col": "value", "group_col": "group", "reported_n": 24, "units": {"value": "MPa"}},
    {"analysis_id": "G1", "analysis_type": "two_group_comparison", "source_rel": "data.csv", "group_col": "group", "group_a": "A", "group_b": "B", "y_col": "value", "primary_test": "welch_t", "family_id": "primary", "sensitivity_iqr": true, "reported_n": 24},
    {"analysis_id": "M1", "analysis_type": "multi_group_comparison", "source_rel": "data.csv", "group_col": "cultivar", "y_col": "value", "family_id": "primary", "reported_n": 24},
    {"analysis_id": "O1", "analysis_type": "ols_regression", "source_rel": "data.csv", "x_cols": ["dose", "temp"], "y_col": "value", "family_id": "primary", "reported_n": 24}
  ],
  "interpretations": [
    {"claim_id": "CL1", "analysis_id": "G1", "conclusion": "{computed_summary}", "assumptions_and_limits": "Observational association; disclose confounders, IQR and LOO sensitivity."}
  ],
  "exceptions": [], "contract_fields": {}, "file_map": {}
}
```
SQLite 补 `"table_name"`；自定义缺失码填 `"missing_tokens_by_column"`；二分类指定 `"group_a"`/`"group_b"`/`"event_level"`；副本对账填 `"compare_snapshot"`。详见 [assets/stats-spec-template.json](assets/stats-spec-template.json) 与 [references/domain-rules.md](references/domain-rules.md)。

## 四、执行构建与独立终验（`build` + `verify`）

```bash
python3 -B "$ENGINE" build --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT" --spec "$SPEC" --index "$WORK/material-index.json"
python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --with-domain --report "$WORK/delivery-review.json"
```

## 五、`output_contract` 合规与交付清点

- **契约与软告警分离**：`result.json` 自动锁定 `case_id` 与 `status` 枚举；自定义字段写 `contract_fields`/`result_extra`，自定义文件经 `file_map` 映射。因果措辞提醒、HC3 翻转、局部不可估计次要分析与 LOO 波动仅入 `warnings[]`，不误降 `partial`。
- **表格 1:1 核验**：核对 `validation.json`（`passed=true`）、`statistical-report.md`（零原始字典转储，执行汇总表与 `statistical-results.csv` 1:1 对齐，含分组描述/事后/回归/列联表）、`sample-accounting.csv` 与 `statistical-assumptions-and-sensitivity.csv`。
