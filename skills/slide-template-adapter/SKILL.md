---
name: slide-template-adapter
description: Native academic PPTX template migration and template-based deck builder with non-invasive 2D edge-band probing (zero perturbation on clean templates), card/group/theme-aware WCAG contrast adaptation, 4:3/16:9 narrow-canvas grouped pull-in, internal slide hyperlink rebinding, single-pass auto-reverting font micro-refit, signed-bar-safe native charts/workbooks, merged tables, cropped images, speaker notes, font-substitution audit, and PyMuPDF PDF geometry audit.
license: MIT
metadata:
  version: "6.1.0"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 学术演示稿模板适配引擎（Slide Template Adapter v6.1.0）

> 预算护栏：**64 请求 / 900 秒 / 16,384 tokens**。两命令闭环：**盘点 (`init`) → 选定模式编排 (`deck-spec.json`) → 原生构建、实测微调与验收 (`build`)**；样例见 [assets/deck-spec-template.json](./assets/deck-spec-template.json)，字段字典见 [references/domain-rules.md](./references/domain-rules.md)。

## 核心原则
1. **零模板改写 + 干净页面零扰动**：直接基于目标 `template.pptx` 真实母版、色板与版式成稿，绝不改写模板 XML（保存后核验 `template_xml_changed == []`）；已在安全边距内且无 2D 页眉页脚碰撞的原生占位框与舒适排版的文字框保持原始坐标与字号零扰动。
2. **智能对比度与非侵入式页眉避让**：深浅背景翻色严格尊重形状底色、底层白色卡片/组合底框、背景图 `blipFill` 与母版 `txStyles` 继承，仅对真实低对比度（WCAG < 3.0）文字翻色；具备 LibreOffice 与 PyMuPDF 时实测母版/版式页眉页脚（缺失时自动平滑回退 XML 测量并兼容极简/非标版式）。
3. **单次安全字号微调（不优即回退）**：仅当实测标题/正文/表头越框（`> 3.5 pt`）或触及页边且未列于 `lock_size_ids` 时执行最多 1 轮微调（保底：标题 `>= 16 pt`、正文 `>= 11 pt`、表头 `>= 9.5 pt`）；未严格降溢出或遇异常即自动回退初稿。
4. **100% 原生保真 + 非阻断交付**：完整保留精确页数、原生图表与内嵌 `.xlsx`（负值柱安全）、合并单元格表格、图片裁切、组合图形、跨页内部链接与全部讲稿；所有软审计仅入 `warnings[]`，有效成稿保持 `result.json["status"] == "completed"`。

## 第 1 步：盘点目标模板、原稿与材料（`init`）

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" init --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/deck-spec.starter.json /app/work/deck-spec.json
```

仅首次复制草稿。阅读 `/app/work/corpus-digest.md` 与 `/app/work/pptx-inventory.json`，核对目标模板 `masters[].layouts[].placeholders`（索引、`name`、占位符 `idx` 与边界）及源稿每页对象的整数 `shape_id`。

## 第 2 步：编排 `deck-spec.json`（双模式任选其一）

### 模式 A：原稿迁入目标模板（同时提供 `starting_deck_rel` + `template_rel`）
- **A1 零配置全册自动迁移（首选）**：设 `"mode": "from_template"` 与 `"slides": []`，引擎自动按原页序迁移全部页面、匹配目标版式、执行窄画布收进，并原样保留页数、讲稿、图表/工作簿、合并表与裁切图：
```json
{"case_id": "ADAPT_01", "mode": "from_template", "template_rel": "target_template.pptx", "starting_deck_rel": "starting.pptx", "slides": []}
```
- **A2 显式版式/槽位映射**：按成稿顺序列出每个 `source_slide`（从 1 起），指定 `master_index`/`layout_index`/`layout_name`、可选 `lock_size_ids` 与 `slots: [{"shape_id": 3, "idx": 1}]`（或归一化 `box: [l, t, w, h]`）。
- **A3 整页等比保留迁移**：需保持源页元素相对比例与组合构图时设 `"mode": "adapt_existing"`（可配 `layout_map` 与 `"slides": []`）。

### 模式 B：无原稿，基于论文/数据套模板新建（仅 `template_rel`，省略 `starting_deck_rel`）
设 `"mode": "from_template"` + `"template_rel"`，逐页提供 `slide_number`、`layout_index`/`layout_name`、`narrative_role`、`title`、`bullets`、`speaker_notes`、`source_anchors` 及可选媒体（`table`/`chart`/`image_rel`/`pdf_crop` 四选一）。

## 第 3 步：构建、实测微调与验收（`build`）

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" build --spec /app/work/deck-spec.json --index /app/work/material-index.json \
  --case /input/case.json --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_pptx_deck.py /app/output /input
```

1. **适配台账**：核查 `template-adaptation-audit.json`（`template_xml_changed == []`、`edge_band_probe`、`edge_text_verification`、`micro_refit`、`contrast_adaptations`、`font_substitution_audit`、`pdf_geometry_summary`）与 `slide-diff-ledger.json`（`reopened_verified: true`）。
2. **视觉目检**：查看 `/app/work/before_after_diff.png` 与 `/app/output/deck_contact_sheet.png`（无 LibreOffice/PyMuPDF 时加 `--no-preview` / `--skip-preview` 仍正常成稿）。

## `output_contract` 交付核对清单
- [ ] **主文件命名**：`/app/output/` 中的 `.pptx`（及要求的 `.pdf`）与 `output_contract` / `task.md` 指定文件名一致。
- [ ] **状态与保真**：确认 `result.json["status"] == "completed"`、`template_xml_changed == []`、页数与讲稿完整无损。
- [ ] **完整性验证**：确认 `template-adaptation-audit.json`、`slide-diff-ledger.json`、`validation.json` 齐全，且 `verify_pptx_deck.py` 返回 `VERIFY PASS`。
