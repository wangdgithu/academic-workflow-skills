#!/usr/bin/env python3
"""v7.0.0 surgical upgrade tests for academic-slide-editor:
1. Cropped source picture replacement defaults cleanly to reset_crop=True (no crash) and logs crop_reset
2. replace_paragraphs supports optional `old` and paragraph expansion cleanly
3. No-op slide/patch in edit_existing succeeds cleanly as unchanged_verified with untouched XML preserved
4. action='delete' removes target slide, adjusts expected slide count, and preserves untouched slide SHA-256
5. Guarded touched-page-only apply_touched_fixfit shrinks ONLY flagged pages (untouched slide XML 100% invariant)
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import native_deck as nd
import ppt_engine as engine

try:
    from pptx import Presentation
    from pptx.util import Pt
    HAS_PPTX = True
except ImportError:
    HAS_PPTX = False


@unittest.skipUnless(HAS_PPTX, "python-pptx/Pillow required")
class TestV7AcademicSlideEditor(unittest.TestCase):
    def _setup(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = pathlib.Path(td.name)
        inp, work, out = root / "in", root / "work", root / "out"
        from fixture import create
        spec = create(inp, True)
        args = ["--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(engine.main(["init", *args]), 0)
        return inp, work, out, args, spec

    def _build(self, work, args, spec):
        sp = work / "deck-spec-v7.json"
        sp.write_text(json.dumps(spec), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = engine.main(["build", *args, "--spec", str(sp), "--index", str(work / "material-index.json"), "--no-preview"])
        return rc, buf.getvalue()

    def test_cropped_image_optional_old_expand_and_noop_slide(self) -> None:
        inp, work, out, args, spec = self._setup()
        # Apply a crop to slide 1 picture in starting.pptx before init
        src_p = inp / "starting.pptx"
        prs = Presentation(str(src_p))
        pic = next(s for s in prs.slides[0].shapes if nd.is_picture(s))
        pic.crop_left = 0.12
        body_s1 = prs.slides[0].shapes[1]
        prs.save(str(src_p))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(engine.main(["init", *args]), 0)

        s3_hash = nd.snapshot(Presentation(str(src_p)).slides[2])
        spec["slides"] = [
            {
                "slide_number": 1,
                "edit_reason": "Swap cropped picture without explicit reset_crop & expand paragraphs without old",
                "patches": [
                    {"shape_id": pic.shape_id, "operation": "replace_image", "image_rel": "revision.png"},
                    {"shape_id": body_s1.shape_id, "operation": "replace_paragraphs", "new": "Line A\nLine B\nLine C"},
                ],
            },
            {
                "slide_number": 3,
                "edit_reason": "Verification pass with no actual text change",
                "patches": [
                    {"shape_id": prs.slides[2].shapes[1].shape_id, "operation": "replace_text", "old": "same", "new": "same"},
                ],
            },
        ]
        rc, log = self._build(work, args, spec)
        self.assertEqual(rc, 0, log)
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(res["status"], "completed")
        deck = Presentation(str(out / "final.pptx"))
        self.assertEqual(deck.slides[0].shapes[1].text, "Line A\nLine B\nLine C")
        self.assertEqual(nd.snapshot(deck.slides[2]), s3_hash)
        ledger = json.loads((out / "slide-diff-ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(ledger[0]["operations"][0].get("crop_reset"), True)
        self.assertEqual(ledger[1]["action"], "unchanged_verified")
        self.assertTrue(all(d.get("reopened_verified") for d in ledger))

    def test_delete_slide_action_and_untouched_sha256(self) -> None:
        inp, work, out, args, spec = self._setup()
        before = Presentation(str(inp / "starting.pptx"))
        s3_hash = nd.snapshot(before.slides[2])

        spec["slide_count_target"] = 2
        spec["slides"] = [
            spec["slides"][0],
            {"slide_number": 2, "action": "delete", "edit_reason": "Drop redundant backup table slide"},
        ]
        rc, log = self._build(work, args, spec)
        self.assertEqual(rc, 0, log)
        deck = Presentation(str(out / "final.pptx"))
        self.assertEqual(len(deck.slides), 2)
        # Original slide 3 moved to final index 2 and kept 100% identical XML!
        self.assertEqual(nd.snapshot(deck.slides[1]), s3_hash)
        ledger = json.loads((out / "slide-diff-ledger.json").read_text(encoding="utf-8"))
        self.assertTrue(any(d["action"] == "deleted_slide" and d["slide_number"] == 2 for d in ledger))
        report = (out / "slide-diff-report.md").read_text(encoding="utf-8")
        self.assertIn("已删除原第 2 页", report)

    def test_apply_touched_fixfit_strictly_preserves_untouched_slides(self) -> None:
        inp, work, out, args, spec = self._setup()
        test_pptx = work / "fixfit_test.pptx"
        prs = Presentation(str(inp / "starting.pptx"))
        for r in prs.slides[0].shapes[1].text_frame.paragraphs[0].runs:
            r.font.size = Pt(20)
        prs.save(str(test_pptx))

        s2_before = nd.snapshot(Presentation(str(test_pptx)).slides[1])
        s3_before = nd.snapshot(Presentation(str(test_pptx)).slides[2])

        meta = nd.apply_touched_fixfit(test_pptx, flagged_pages=[1], scale=0.85, min_body_pt=12.0)
        self.assertEqual(meta["pages_touched"], [1])
        self.assertGreater(meta["runs_adjusted"], 0)

        after = Presentation(str(test_pptx))
        # Flagged slide 1 shrunk from 20pt -> 17pt
        self.assertAlmostEqual(after.slides[0].shapes[1].text_frame.paragraphs[0].runs[0].font.size.pt, 17.0, places=1)
        # Untouched slides 2 & 3 remain 100% XML-identical!
        self.assertEqual(nd.snapshot(after.slides[1]), s2_before)
        self.assertEqual(nd.snapshot(after.slides[2]), s3_before)


if __name__ == "__main__":
    unittest.main()
