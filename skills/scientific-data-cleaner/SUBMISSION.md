# 提交说明 — 科研数据清洗与零漂移质控引擎（Scientific Data Cleaner v5.0）

## 好任务

科研数据表（尤其是含编码/存储故障、独立单位列、排版科学计数法、哨兵缺失码、近似重复主键与质控规则的实验或汇总转录表）在进入统计和绘图前，最常出现静默用均值或 `0` 填补 `-999`/`ND`/`<LOD`、混淆真值 `0` 与未检出、忽略独立 `unit_column` 或 SI 单位大小写（`mW` ≠ `MW`）、把 `m²` 误判为数值幂次、截断 ≥16 位数字 ID 或前导零，以及清洗报告与落盘 CSV 口径脱节等问题。本 Skill 面向表格级科研数据清洗与可审计质控，明确不做静默插补、不替用户做总体外推或因果推断。

## 好作品

采用零外部依赖的纯 Python 3.9+ 标准库双脚本内核（`scripts/clean_engine.py` + `scripts/core_guardrails.py`）与三步轻量闭环（`init` 只读字节体检 → 精修 `clean-spec.json` → `build` 构建反算与 `verify_delivery.py` 独立复核）：

- **顺序无关去重与冲突台账**：支持 `authority`/`consistent_superset`/`hold`/`most_complete` 与字典 `key_aliases`，保留逐字段 diff；未解冲突组保留原行并标记 `UNRESOLVED_DUPLICATE_CONFLICT`，不静默拼接杂交行。
- **带单位零值守卫与五态分离**：真值 `0`（如 `0 mW`、`0.00 mg/L`、`-0.0`）受哨兵守卫保护，与空白、`invalid_sentinel`、`not_detected`、`below_LOD` 严格分离并记录 `*_status` 列与截尾上下界。
- **可逆科学计数法与精确 SI 换算**：全程 `Decimal` + `Fraction` 逆算校验 `1.25 × 10⁻³`、`< 0.50 mg/L` 并保护 `m²`/`cm⁻²` 单位幂次；支持大小写敏感独立 `unit_column` 与仿射温标换算；长数字 ID 与前导/尾随零原样保真。
- **契约对齐与可复现交付**：自动适配 `output_contract`、`file_map` 与 `contract_fields`，生成清洗后 CSV、单元格变更日志、`reproduce_clean.py` 与 `verify_delivery.py`，报告统计全部重读落盘 CSV 反算。

## 好效果

- 已通过离线单元测试（`python3 -B -m unittest discover -s tests -v`）与 6 项对抗护栏消融（`python3 -B benchmarks/run_ablation.py`，覆盖禁止静默填补、未映射单位、表文对账失配、漏表、输入篡改与越界表述）。
- 边界与限制：依赖任务明确给出主表字典、单位换算及去重策略；对于含歧义斜杠日期或存在未裁决字段冲突的重复主键，引擎选择诚实打标并保留原行，不作猜测性覆盖。
