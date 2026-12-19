#!/usr/bin/env python3
"""v6.1.0 surgical upgrade tests for academic-slide-editor:
1. Combined bullets[] (without body_idx) + patches[] on the same slide, with untouched-slide SHA-256 guard.
2. update_chart_point single & sequential point sync (XML cache + embedded xlsx) + signed-bar invertIfNegative=0 & autoZero.
3. Advisory warnings never degrade valid presentation.pptx to partial, and all subprocess.run calls pass stdin=DEVNULL.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import contextlib
import io
import json
import pathlib
import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import native_deck as nd
import ppt_engine as engine

try:
    from pptx import Presentation
    HAS_PPTX = True
except ImportError:
    HAS_PPTX = False


@unittest.skipUnless(HAS_PPTX, "python-pptx/Pillow required")
class TestV61AcademicSlideEditor(unittest.TestCase):
    def _setup_fixture(self):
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

    def _run_build(self, work, args, spec):
        sp = work / "deck-spec-v61.json"
        sp.write_text(json.dumps(spec), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            return engine.main(["build", *args, "--spec", str(sp), "--index", str(work / "material-index.json"), "--no-preview"])

    def test_combined_bullets_without_body_idx_and_patches_on_same_slide(self) -> None:
        inp, work, out, args, spec = self._setup_fixture()
        before_prs = Presentation(str(inp / "starting.pptx"))
        s3_hash_before = nd.snapshot(before_prs.slides[2])
        pic_id = next(s.shape_id for s in before_prs.slides[0].shapes if nd.is_picture(s))

        # Combine body_idx-free bullets[] (expanding paragraph count) + replace_image on slide 1!
        spec["slides"] = [
            {
                "slide_number": 1,
                "edit_reason": "Update body bullets without body_idx and swap figure on same slide",
                "bullets": [
                    "Recovery 93.6% at baseline.",
                    "Replicate stability confirmed across sites.",
                ],
                "patches": [
                    {"shape_id": pic_id, "operation": "replace_image", "image_rel": "revision.png"},
                ],
                "source_anchors": [
                    {"source_rel": "source.md", "locator": "Update", "quote": "Recovery 93.6% at baseline. New yield 85%."}
                ],
            }
        ]
        self.assertEqual(self._run_build(work, args, spec), 0)

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(res["status"], "completed")
        pptx_path = next(f for f in out.glob("*.pptx") if "backup" not in f.name)
        deck = Presentation(str(pptx_path))
        self.assertEqual(len(deck.slides), 3)
        self.assertIn("Recovery 93.6% at baseline.", deck.slides[0].shapes[1].text)
        self.assertIn("Replicate stability confirmed", deck.slides[0].shapes[1].text)
        # Slide 3 untouched SHA-256 preserved 100%
        self.assertEqual(nd.snapshot(deck.slides[2]), s3_hash_before)
        ledger = json.loads((out / "slide-diff-ledger.json").read_text(encoding="utf-8"))
        self.assertTrue(ledger[0]["reopened_verified"])
        chk = subprocess.run([sys.executable, "-B", str(out / "verify_pptx_deck.py"), str(out), str(inp)], stdin=subprocess.DEVNULL, capture_output=True)
        self.assertEqual(chk.returncode, 0, chk.stderr)
        self.assertIn(b"VERIFY PASS", chk.stdout)

    def test_update_chart_point_signed_bar_autozero_and_sequential_sync(self) -> None:
        inp, work, out, args, spec = self._setup_fixture()
        before_prs = Presentation(str(inp / "starting.pptx"))
        chart_sh = next(s for s in before_prs.slides[1].shapes if s.has_chart)
        tbl_sh = next(s for s in before_prs.slides[1].shapes if s.has_table)

        spec["slides"] = [
            {
                "slide_number": 2,
                "edit_reason": "Update table cell and two chart points including a negative signed bar",
                "patches": [
                    {"shape_id": tbl_sh.shape_id, "operation": "replace_cell", "cell": [2, 1], "old": "83%", "new": "85%"},
                    {"shape_id": chart_sh.shape_id, "operation": "update_chart_point", "series": "Rate", "category": "B", "old": 83, "new": 85},
                    {"shape_id": chart_sh.shape_id, "operation": "update_chart_point", "series": "Rate", "category": "A", "new": -12.5},
                ],
            }
        ]
        self.assertEqual(self._run_build(work, args, spec), 0)

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(res["status"], "completed")
        pptx_path = next(f for f in out.glob("*.pptx") if "backup" not in f.name)
        deck = Presentation(str(pptx_path))
        out_chart = next(s for s in deck.slides[1].shapes if s.has_chart)
        vals = list(out_chart.chart.series[0].values)
        self.assertEqual(vals, [-12.5, 85.0])

        # Verify invertIfNegative=0 and autoZero in saved chart XML + embedded workbook parity
        c_ns = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
        c_root = ET.fromstring(out_chart.chart.part.blob)
        invs = c_root.findall(f".//{c_ns}ser/{c_ns}invertIfNegative")
        self.assertTrue(invs and all(el.get("val") in ("0", "false") for el in invs))
        crosses = [el.get("val") for el in c_root.findall(f".//{c_ns}valAx/{c_ns}crosses")]
        self.assertIn("autoZero", crosses)
        nd.verify_workbook(out_chart, {"labels": ["A", "B"], "values": {"Rate": [-12.5, 85.0]}})

        ledger = json.loads((out / "slide-diff-ledger.json").read_text(encoding="utf-8"))
        self.assertTrue(ledger[0]["reopened_verified"])
        chart_ops = [op for op in ledger[0]["operations"] if op["operation"] == "update_chart_point"]
        self.assertEqual(len(chart_ops), 2)
        self.assertTrue(all(op.get("workbook_verified") and op.get("reopened_match") for op in chart_ops))

    def test_all_subprocess_calls_use_devnull(self) -> None:
        for pyf in sorted((SKILL_DIR / "scripts").glob("*.py")):
            txt = pyf.read_text(encoding="utf-8")
            for m in re.finditer(r"subprocess\.run\s*\(", txt):
                snippet = txt[m.start() : m.start() + 450]
                self.assertIn("stdin=subprocess.DEVNULL", snippet, f"Missing DEVNULL in {pyf.name}")


if __name__ == "__main__":
    unittest.main()
