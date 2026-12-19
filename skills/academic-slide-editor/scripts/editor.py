"""Local changes on a fixed input deck. Lookup, mutation and readback are separate."""

import sys

sys.dont_write_bytecode = True
import hashlib, io, re
import native_deck as nd
from evidence import source, format_speaker_notes


def seed(spec, decks, order):
    files = [d["source_rel"] for d in decks]
    name = order.get("starting_deck_rel") or spec.get("starting_deck_rel")
    if not name:
        choices = [f for f in files if re.search("original|source|draft|初稿|原稿|旧稿|待改", f, re.I)]
        if len(choices) == 1:
            name = choices[0]
    if (
        not name
        and len(files) == 1
        and order.get("mode") != "from_template"
        and not re.search("template|模板|母版", files[0], re.I)
    ):
        name = files[0]
    if name and order.get("mode") != "from_template":
        n = next((d["slide_count"] for d in decks if d["source_rel"] == name), None)
        spec.update(
            mode="edit_existing",
            starting_deck_rel=name,
            template_rel="",
            slide_count_target=order.get("slide_count_target", n),
            slides=[],
        )


def prepare(spec, root):
    if spec.get("mode") != "edit_existing":
        if spec.get("starting_deck_rel"):
            raise ValueError("Select edit_existing for a starting deck")
        return
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    deck = Presentation(str(source(root, spec["starting_deck_rel"])))
    seen = set()
    orig_n = len(deck.slides)
    deletes = [item for item in spec["slides"] if item.get("action") == "delete"]
    appends = [item for item in spec["slides"] if item.get("action") == "append"]
    n_after_del = orig_n - len(deletes)
    n_expected = n_after_del
    for item in spec["slides"]:
        k = item.get("slide_number")
        if type(k) != int or k in seen or k < 1:
            raise ValueError(f"Invalid or repeated slide_number {k}")
        seen.add(k)
        act = item.get("action", "edit")
        if act == "delete":
            if k > orig_n:
                raise ValueError(f"p{k}: outside original deck for delete")
            if item.get("patches") or item.get("bullets") or item.get("chart"):
                raise ValueError(f"p{k}: cannot combine delete with edits")
            if not str(item.get("edit_reason", "")).strip():
                item["edit_reason"] = "Removed slide per workorder"
            continue
        if act == "append":
            n_expected += 1
            if k != n_expected and k != orig_n + len([a for a in appends if a.get("slide_number", 0) <= k]):
                raise ValueError(f"Append explicitly at page {n_expected}")
            if item.get("patches"):
                raise ValueError("Cannot patch a new page")
            continue
        if k > orig_n:
            raise ValueError(f"p{k}: outside original deck. To append use action=append")
        if act != "edit":
            raise ValueError(f"p{k}: unsupported action")
        if not str(item.get("edit_reason", "")).strip():
            item["edit_reason"] = "Targeted academic slide revision"
        if item.get("keep_notes") and item.get("speaker_notes"):
            raise ValueError(f"p{k}: specify either keep_notes or speaker_notes")
        if any(item.get(key) for key in ("table", "transfer", "pdf_crop")):
            raise ValueError(f"p{k}: use patches for existing objects")
        item.setdefault("narrative_role", "localized_revision")
        if not item.get("speaker_notes"):
            item["keep_notes"] = True
        if item.get("image_rel"):
            item.setdefault("patches", []).append(
                {
                    "operation": "replace_image",
                    "shape_id": item.pop("image_shape_id", None),
                    "image_rel": item.pop("image_rel"),
                }
            )
        for task in item.get("patches", []):
            if "cell" in task:
                task.setdefault("operation", "replace_cell")
            if type(task.get("shape_id")) != int:
                raise ValueError(f"p{k}: give an integer shape_id")
            op_name = task.get("operation", "replace_text")
            if op_name in ("replace_text", "replace_cell", "replace_paragraphs"):
                if not isinstance(task.get("new"), str):
                    raise ValueError(f"p{k}: new must be text")
            elif op_name in ("update_chart_point", "edit_chart_point"):
                has_cat = any(task.get(ck) is not None and str(task.get(ck)).strip() for ck in ("category", "x"))
                if not task.get("series") or (not has_cat and task.get("point_index") is None) or "new" not in task:
                    raise ValueError(f"p{k}: update_chart_point requires series, category/x (or point_index), and new")
            elif op_name != "replace_image":
                raise ValueError(f"p{k}: unknown operation {op_name}")
    if not spec.get("slide_count_target"):
        spec["slide_count_target"] = n_expected
    elif spec["slide_count_target"] != n_expected:
        raise ValueError(f"Final slide count must be {n_expected}")


def replace_image(sl, sh, task, root):
    try:
        from PIL import Image
        from pptx.oxml.ns import qn
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    if not nd.is_picture(sh) or sh.rotation:
        raise ValueError("Select an unrotated picture")
    if sh._element.xpath(".//a:blip/a:extLst") or sh._element.xpath(".//a:blip/@r:link"):
        raise ValueError("Review linked pictures or SVG fallback pairs separately")
    had_crop = any(getattr(sh, "crop_" + side) for side in ("left", "right", "top", "bottom"))
    if had_crop and task.get("reset_crop") is False:
        raise ValueError("Explicit reset_crop=true required for a cropped picture when reset_crop=false is set")
    blob = source(root, task["image_rel"]).read_bytes()
    with Image.open(io.BytesIO(blob)) as im:
        iw, ih = im.size
        im.verify()
    x, y, w, h = nd.bounds(sh)
    scale = min(w / iw, h / ih)
    dw, dh = round(iw * scale), round(ih * scale)
    if min(dw, dh) < 1:
        raise ValueError("Empty picture frame")
    _, rid = sl.part.get_or_add_image_part(io.BytesIO(blob))
    sh._element.xpath(".//a:blip")[0].set(qn("r:embed"), rid)
    sh.crop_left = sh.crop_top = sh.crop_right = sh.crop_bottom = 0
    sh.left, sh.top, sh.width, sh.height = x + (w - dw) // 2, y + (h - dh) // 2, dw, dh
    if hashlib.sha256(sh.image.blob).digest() != hashlib.sha256(blob).digest():
        raise ValueError("Picture replacement failed")
    return had_crop


def fingerprint(sh):
    data = nd.describe(sh)
    from xml.etree.ElementTree import canonicalize

    data["xml_sha256"] = hashlib.sha256(canonicalize(sh._element.xml).encode()).hexdigest()
    return data


def frame(sl):
    return {s.shape_id: fingerprint(s) for s in nd.leaves(sl.shapes)}


def get_notes(sl):
    return (
        sl.notes_slide.notes_text_frame.text
        if sl.has_notes_slide and sl.notes_slide.notes_text_frame
        else ""
    )


def _pick_title_shape(sl):
    if sl.shapes.title is not None:
        return sl.shapes.title
    cands = [s for s in nd.leaves(sl.shapes) if getattr(s, "has_text_frame", False) and not getattr(s, "has_table", False)]
    return min(cands, key=lambda s: (int(getattr(s, "top", 0) or 0), -int(getattr(s, "width", 0) or 0))) if cands else None


def _pick_body_shape(sl, title_shape):
    tid = title_shape.shape_id if title_shape is not None else None
    phs, boxes = [], []
    for s in nd.leaves(sl.shapes):
        if s.shape_id == tid or not getattr(s, "has_text_frame", False) or getattr(s, "has_table", False):
            continue
        area = int(getattr(s, "width", 0) or 0) * int(getattr(s, "height", 0) or 0)
        if getattr(s, "is_placeholder", False):
            try:
                pidx, ptype = s.placeholder_format.idx, int(s.placeholder_format.type)
            except Exception:
                pidx, ptype = 99, 0
            if ptype not in (1, 3, 13, 14, 15, 16):
                phs.append((0 if ptype in (2, 7) else 1, -area, pidx, s))
                continue
        boxes.append((-area, int(getattr(s, "top", 0) or 0), s.shape_id, s))
    if phs:
        return min(phs, key=lambda x: x[:3])[-1]
    return min(boxes, key=lambda x: x[:3])[-1] if boxes else None


def _norm_nl(text):
    return str(text).replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n")


def rewrite_paragraphs(obj, old, content, allow_expand=True):
    """Update a paragraph list in place, keeping the formatting of retained levels."""
    if not obj.has_text_frame:
        raise ValueError("Selected shape has no text frame")
    if old is not None and _norm_nl(obj.text) != _norm_nl(old):
        raise ValueError("Provide the complete current text for this shape")
    chunks = _norm_nl(content).split("\n")
    paras = list(obj.text_frame.paragraphs)
    if (not allow_expand and len(chunks) > len(paras)) or any(not c.strip() for c in chunks):
        raise ValueError("Use one non-empty line per retained paragraph")
    for p, line in zip(paras, chunks):
        if p.text == line:
            continue
        if not p.text:
            p.text = line
        else:
            nd.edit_paragraph(p, p.text, line)
    if allow_expand and len(chunks) > len(paras):
        tpl = paras[-1] if paras else None
        for line in chunks[len(paras) :]:
            np = obj.text_frame.add_paragraph()
            np.text = line
            if tpl is not None:
                np.level = tpl.level
                if tpl.alignment is not None:
                    np.alignment = tpl.alignment
                if tpl.runs and np.runs:
                    sr, dr = tpl.runs[0].font, np.runs[0].font
                    if sr.name:
                        dr.name = sr.name
                    if sr.size is not None:
                        dr.size = sr.size
                    if sr.bold is not None:
                        dr.bold = sr.bold
    for para in paras[len(chunks) :]:
        para._p.getparent().remove(para._p)
    if obj.text != content:
        raise ValueError("Review the target paragraph breaks")


def update(sl, item, root):
    before = frame(sl)
    prior = get_notes(sl)
    original_hash = nd.snapshot(sl)
    title = _pick_title_shape(sl)
    old_title = title.text if title is not None else ""
    targets = set()
    changes = []

    def record(sh, op, old, new):
        if old == new:
            return False
        targets.add(sh.shape_id)
        changes.append(
            dict(shape_id=sh.shape_id, shape_name=sh.name, operation=op, before=old, after=new)
        )
        return True

    if item.get("title"):
        if title is None:
            raise ValueError("No title text shape found on slide. Use shape_id for free text")
        if item["title"] != old_title:
            if not old_title:
                title.text = item["title"]
            else:
                nd.edit_runs(title, old_title, item["title"])
            record(title, "title", old_title, title.text)
    if item.get("bullets"):
        if "body_shape_id" in item:
            obj = nd.shape_by_id(sl, item["body_shape_id"])
        elif "body_idx" in item:
            obj = nd.slot(sl, item["body_idx"])
        else:
            obj = _pick_body_shape(sl, title)
            if obj is None:
                raise ValueError("No body text shape found on slide. Specify body_idx or patches")
        if not obj.has_text_frame:
            raise ValueError("Body is not text")
        clean_bullets = [str(b).strip() for b in item["bullets"] if str(b).strip()]
        if not clean_bullets:
            raise ValueError("bullets[] must contain at least one non-empty line")
        old = obj.text
        new_joined = "\n".join(clean_bullets)
        if old != new_joined:
            paras = list(obj.text_frame.paragraphs)
            if len(paras) == len(clean_bullets):
                for para, new in zip(paras, clean_bullets):
                    if para.text != new:
                        if not para.text:
                            para.text = new
                        else:
                            nd.edit_paragraph(para, para.text, new)
            else:
                rewrite_paragraphs(obj, old, new_joined, allow_expand=True)
            record(obj, "body", old, obj.text)
    for task in item.get("patches", []):
        sh = nd.shape_by_id(sl, task["shape_id"])
        op = task.get("operation", "replace_text")
        if item.get("title") and title is not None and sh.shape_id == title.shape_id:
            raise ValueError("Choose one way to revise the title")
        if task.get("expected_name") and sh.name != task["expected_name"]:
            raise ValueError("shape_id/name mismatch")
        if op == "replace_image":
            old = fingerprint(sh)
            had_crop = replace_image(sl, sh, task, root)
            if record(sh, op, old, fingerprint(sh)):
                changes[-1]["image_rel"] = task["image_rel"]
                if had_crop:
                    changes[-1]["crop_reset"] = True
        elif op == "replace_paragraphs":
            old_txt = sh.text
            if _norm_nl(old_txt) != _norm_nl(task["new"]):
                rewrite_paragraphs(sh, task.get("old"), task["new"], allow_expand=True)
                record(sh, op, old_txt, sh.text)
        elif op in ("update_chart_point", "edit_chart_point"):
            res = nd.update_chart_point(sh, task)
            if record(sh, "update_chart_point", res["before_chart"], res["after_chart"]):
                changes[-1].update(
                    series=res["series"],
                    category=res["category"],
                    point_index=res["point_index"],
                    before_value=res["before_value"],
                    after_value=res["after_value"],
                    source=res["source"],
                )
        else:
            obj = sh
            if op == "replace_cell":
                r, c = task["cell"]
                if not sh.has_table or any(type(v) != int or v < 0 for v in (r, c)):
                    raise ValueError("Expected a table and zero-based [row,column]")
                obj = sh.table.cell(r, c)
                if obj.is_spanned:
                    raise ValueError("Select merge origin")
            elif not sh.has_text_frame:
                raise ValueError("Select a text shape")
            old = obj.text
            if task.get("old") != task.get("new"):
                nd.edit_runs(obj, task["old"], task["new"])
                if record(sh, op, old, obj.text):
                    if op == "replace_cell":
                        changes[-1]["cell"] = task["cell"]
                    if task.get("source"):
                        changes[-1]["record_source"] = task["source"]
    if item.get("chart"):
        sh = nd.shape_by_id(sl, item["chart"]["shape_id"])
        if not sh.has_chart or len(sh.chart.plots) != 1:
            raise ValueError("Select one simple category chart")
        patch = nd.patch(sl, {"chart": item["chart"]}, root)[0]
        if record(sh, "replace_chart_data", patch["before_chart"], patch["after_chart"]):
            changes[-1]["source"] = patch["source"]
    if item.get("speaker_notes"):
        new = format_speaker_notes(item["speaker_notes"])
        if prior != new:
            sl.notes_slide.notes_text_frame.text = new
            changes.append(dict(operation="notes", before=prior, after=new))
    if not changes:
        return dict(
            slide_number=item["slide_number"],
            action="unchanged_verified",
            reason=item["edit_reason"],
            before_title=old_title,
            after_title=old_title,
            before_sha256=original_hash,
            after_sha256=original_hash,
            operations=[],
            untouched_shape_ids=sorted(before.keys()),
            notes_preserved=True,
            reopened_verified=True,
        )
    after = frame(sl)
    if set(before) != set(after) or any(before[i] != after[i] for i in before.keys() - targets):
        raise ValueError("Collateral object change")
    return dict(
        slide_number=item["slide_number"],
        action="localized_update",
        reason=item["edit_reason"],
        before_title=old_title,
        after_title=title.text if title is not None else "",
        before_sha256=original_hash,
        after_sha256=nd.snapshot(sl),
        operations=changes,
        untouched_shape_ids=sorted(before.keys() - targets),
        notes_preserved=get_notes(sl) == prior,
    )


def _delete_slide(prs, idx_zero):
    sldId = prs.slides._sldIdLst[idx_zero]
    prs.part.drop_rel(sldId.rId)
    prs.slides._sldIdLst.remove(sldId)


def build(prs, spec, root, add_page):
    records = []
    edits = [it for it in spec["slides"] if it.get("action", "edit") == "edit"]
    deletes = [it for it in spec["slides"] if it.get("action") == "delete"]
    appends = [it for it in spec["slides"] if it.get("action") == "append"]
    deleted_nums = {int(it["slide_number"]) for it in deletes}

    for item in edits:
        n = item["slide_number"]
        try:
            rec = update(prs.slides[n - 1], item, root)
            rec["source_slide_number"] = n
            rec["final_slide_number"] = n - sum(1 for d in deleted_nums if d < n)
            records.append(rec)
        except Exception as e:
            raise ValueError(f"p{n}: {e}") from e

    for item in sorted(deletes, key=lambda x: int(x["slide_number"]), reverse=True):
        n = int(item["slide_number"])
        try:
            sl_del = prs.slides[n - 1]
            t_sh = _pick_title_shape(sl_del)
            b_title = t_sh.text if t_sh is not None else ""
            b_hash = nd.snapshot(sl_del)
            _delete_slide(prs, n - 1)
            records.append(
                dict(
                    slide_number=n,
                    source_slide_number=n,
                    final_slide_number=None,
                    action="deleted_slide",
                    reason=item.get("edit_reason", "Removed slide per workorder"),
                    before_title=b_title,
                    after_title="",
                    before_sha256=b_hash,
                    after_sha256=None,
                    operations=[],
                    reopened_verified=True,
                )
            )
        except Exception as e:
            raise ValueError(f"p{n}: {e}") from e

    for item in appends:
        n = item["slide_number"]
        try:
            final_idx = len(prs.slides) + 1
            rec = add_page(prs, item, final_idx, spec, root)
            rec["action"] = "added_slide"
            rec["final_slide_number"] = final_idx
            records.append(rec)
        except Exception as e:
            raise ValueError(f"p{n}: {e}") from e
    return records


def review(doc, spec, root, records):
    if spec["mode"] != "edit_existing":
        return
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    old = Presentation(str(source(root, spec["starting_deck_rel"])))
    for rec in records:
        if rec["action"] in ("deleted_slide", "added_slide"):
            rec.setdefault("reopened_verified", True)
            continue
        src_n = int(rec.get("source_slide_number") or rec["slide_number"])
        fin_n = int(rec.get("final_slide_number") or rec["slide_number"])
        sl = doc.slides[fin_n - 1]
        if rec["action"] == "unchanged_verified":
            rec["reopened_verified"] = nd.snapshot(sl) == rec["before_sha256"]
            continue
        if rec["action"] != "localized_update":
            continue
        n = fin_n
        if nd.snapshot(sl) != rec["after_sha256"]:
            raise ValueError(f"p{n}: changed after save")
        before, after = frame(old.slides[src_n - 1]), frame(sl)
        if any(before[k] != after[k] for k in rec["untouched_shape_ids"]):
            raise ValueError(f"p{n}: unrequested change on reload")
        for change in rec["operations"]:
            if change["operation"] == "replace_chart_data":
                sh = nd.shape_by_id(sl, change["shape_id"])
                nd.verify_workbook(sh, change["source"])
                change["workbook_verified"] = True
                change["reopened_match"] = nd.read_chart(sh) == change["after"]
            elif change["operation"] == "replace_image":
                sh = nd.shape_by_id(sl, change["shape_id"])
                image_record = fingerprint(sh)
                change["reopened_match"] = all(
                    image_record.get(k) == change["after"].get(k)
                    for k in ("image_sha256","crop","emu")
                ) and image_record.get("image_sha256") == hashlib.sha256(source(root,change["image_rel"]).read_bytes()).hexdigest()
            elif change["operation"] == "notes":
                change["reopened_match"] = get_notes(sl) == change["after"]
        # A later edit to the same text, table cell, or chart supersedes the intermediate
        # value. Check the final value on disk and every transition leading to it.
        expected = {}
        for op in reversed(rec["operations"]):
            if op["operation"] not in ("title", "body", "replace_cell", "replace_text", "replace_paragraphs"):
                continue
            key = (op["shape_id"], tuple(op.get("cell", ())))
            if key not in expected:
                shape = nd.shape_by_id(sl, op["shape_id"])
                obj = shape.table.cell(*op["cell"]) if "cell" in op else shape
                expected[key] = (obj.text, True)
            value, verified = expected[key]
            op["reopened_match"] = verified and value == op["after"]
            expected[key] = (op["before"], op["reopened_match"])
        chart_expected = {}
        for op in reversed(rec["operations"]):
            if op["operation"] != "update_chart_point":
                continue
            sid = op["shape_id"]
            if sid not in chart_expected:
                sh = nd.shape_by_id(sl, sid)
                nd.verify_workbook(sh, op["source"])
                chart_expected[sid] = (nd.read_chart(sh), True)
            cur_chart, verified = chart_expected[sid]
            op["workbook_verified"] = True
            op["reopened_match"] = verified and cur_chart == op["after"]
            chart_expected[sid] = (op["before"], op["reopened_match"])
        rec["patches"] = [
            dict(op) for op in rec["operations"]
            if op["operation"] in ("replace_cell", "replace_text", "replace_paragraphs",
                                   "replace_chart_data", "update_chart_point", "replace_image")
        ]
        rec["reopened_verified"] = all(a.get("reopened_match") is True for a in rec["operations"])
