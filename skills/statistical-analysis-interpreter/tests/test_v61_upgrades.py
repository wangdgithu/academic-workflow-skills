#!/usr/bin/env python3
"""v6.1.0 regression & feature tests for statistical-analysis-interpreter:
1) Clean publication-grade statistical-report.md (Executive Results Table synced 1:1 with CSV,
   Per-Group Descriptive Table, Pairwise Post-Hoc / OLS / Contingency tables, zero raw dict dumps).
2) Low-cardinality integer group-code detection in init (UCI Wine / clinical arm/stage).
3) Consistent estimate_summary.ci95 across test families (MWU, ANOVA/KW, OLS R2, 2x2 RD/OR/RR).
4) Dunn's post-hoc (p_dunn_holm), OLS Cook's D + AIC/BIC + HC3-vs-OLS significance flip (advisory),
   and 2x2 Woolf / Haldane-Anscombe OR 95% CI.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv
import json
import math
import pathlib
import re
import subprocess
import tempfile
import unittest

SKILL_DIR = pathlib.Path(__file__).resolve().parents[1]
ENGINE = SKILL_DIR / "scripts" / "stats_engine.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import stats_engine as se


class TestStatsV61Upgrades(unittest.TestCase):
    def test_int_group_code_detection_wine_style(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            rows = ["cultivar,alcohol,malic_acid,proline"]
            for g in (1, 2, 3):
                for i in range(12):
                    alc = 11.5 + g * 0.9 + (i % 4) * 0.15
                    mal = 1.4 + g * 0.4 + (i % 3) * 0.2
                    pro = 420.0 + g * 260.0 + i * 11.5
                    rows.append(f"{g},{alc:.3f},{mal:.3f},{pro:.2f}")
            (inp / "wine.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "V61_WINE_INIT"}), encoding="utf-8")

            r1 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"),
                 "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            prof = json.loads((work / "data-profile.json").read_text(encoding="utf-8"))
            cult_col = next(c for c in prof["profiles"][0]["columns"] if c["column"] == "cultivar")
            self.assertTrue(cult_col["is_int_group_code"])
            starter = json.loads((work / "stats-spec.starter.json").read_text(encoding="utf-8"))
            an_by_type = {a["analysis_type"]: a for a in starter["analyses"]}
            self.assertIn("multi_group_comparison", an_by_type)
            self.assertEqual(an_by_type["multi_group_comparison"]["group_col"], "cultivar")
            self.assertEqual(an_by_type["multi_group_comparison"]["y_col"], "proline")
            self.assertNotIn("cultivar", an_by_type["ols_regression"]["x_cols"])

            r2 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(work / "stats-spec.starter.json"),
                 "--case", str(inp / "case.json"), "--input", str(inp), "--index", str(work / "material-index.json"),
                 "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

    def test_dunn_posthoc_and_multigroup_ci95(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = pathlib.Path(td)
            rows = ["grp,y"]
            for i in range(10):
                rows.append(f"G1,{1.0 + i * 0.3:.3f}")
                rows.append(f"G2,{8.0 + i * 0.4:.3f}")
                rows.append(f"G3,{20.0 + (i ** 2) * 0.5:.3f}")
            (inp / "mg.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            r, err, _ = se._run_analysis(
                {"analysis_id": "MG1", "analysis_type": "multi_group_comparison",
                 "source_rel": "mg.csv", "group_col": "grp", "y_col": "y", "primary_test": "kruskal_wallis"},
                inp,
            )
            self.assertEqual(err, [])
            self.assertIsNotNone(r["kruskal_wallis"]["epsilon_squared_ci95"])
            self.assertIsNotNone(r["one_way_anova"]["eta_squared_ci95"])
            self.assertIsNotNone(r["estimate_summary"]["ci95"])
            self.assertEqual(len(r["pairwise_posthoc"]), 3)
            for pw in r["pairwise_posthoc"]:
                self.assertIn("p_dunn", pw)
                self.assertIn("p_dunn_holm", pw)
                self.assertIsNotNone(pw["p_dunn_holm"])
                self.assertGreaterEqual(pw["p_dunn_holm"], pw["p_dunn"])
                self.assertLessEqual(pw["p_dunn_holm"], 1.0)
            g1_g3 = next(p for p in r["pairwise_posthoc"] if p["pair"] == "G1 - G3")
            self.assertLess(g1_g3["p_dunn_holm"], 0.001)

    def test_ols_cooks_d_aic_bic_hc3_flip_and_r2_ci95(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = pathlib.Path(td)
            # High-leverage outlier creating Cook's D > 4/n and OLS vs HC3 p-value flip
            xs = [float(i) for i in range(1, 20)] + [40.0]
            ys = [2.0 + 0.05 * x + (0.6 if i % 2 == 0 else -0.6) for i, x in enumerate(xs[:-1])] + [14.0]
            (inp / "ols.csv").write_text(
                "x,y\n" + "\n".join(f"{x},{y}" for x, y in zip(xs, ys)) + "\n", encoding="utf-8"
            )
            r, err, warns = se._run_analysis(
                {"analysis_id": "O1", "analysis_type": "ols_regression", "source_rel": "ols.csv", "x_cols": ["x"], "y_col": "y"},
                inp,
            )
            self.assertEqual(err, [])
            self.assertEqual(r["status"], "ok")
            self.assertIsNotNone(r["r_squared_ci95"])
            self.assertIsNotNone(r["estimate_summary"]["ci95"])
            self.assertGreater(r["cooks_d"]["max"], r["cooks_d"]["threshold_4_over_n"])
            self.assertGreaterEqual(r["cooks_d"]["influential_count"], 1)
            self.assertIsInstance(r["aic"], float)
            self.assertIsInstance(r["bic"], float)
            self.assertGreater(r["bic"], r["aic"])  # log(20) > 2
            self.assertIn("x", r["hc3"]["sig_flip_terms"])
            self.assertTrue(any("OLS vs HC3 significance flips" in w for w in warns))

    def test_2x2_woolf_haldane_or_rr_ci95(self) -> None:
        rd1 = se._newcombe_risk_diff_ci(14, 20, 5, 20)
        rd2 = se._newcombe_risk_diff_ci(5, 20, 14, 20)
        self.assertEqual(rd1["odds_ratio_ci_method"], "Woolf")
        exp_or = (14 * 15) / (6 * 5)
        self.assertAlmostEqual(rd1["odds_ratio"], exp_or, places=10)
        z = -se.statistics.NormalDist().inv_cdf(0.025)
        se_l = math.sqrt(1 / 14 + 1 / 6 + 1 / 5 + 1 / 15)
        self.assertAlmostEqual(rd1["odds_ratio_ci95"][0], math.exp(math.log(exp_or) - z * se_l), places=10)
        self.assertAlmostEqual(rd1["odds_ratio_ci95"][1], math.exp(math.log(exp_or) + z * se_l), places=10)
        # Reciprocal symmetry under group reversal
        self.assertAlmostEqual(rd1["odds_ratio_ci95"][0], 1.0 / rd2["odds_ratio_ci95"][1], places=10)
        self.assertAlmostEqual(rd1["odds_ratio_ci95"][1], 1.0 / rd2["odds_ratio_ci95"][0], places=10)
        self.assertIsNotNone(rd1["risk_ratio_ci95"])

        # Zero cell -> Haldane-Anscombe +0.5 correction
        rd0 = se._newcombe_risk_diff_ci(10, 10, 2, 10)
        self.assertIsNone(rd0["odds_ratio"])
        self.assertEqual(rd0["odds_ratio_ci_method"], "Haldane-Anscombe")
        self.assertGreater(rd0["odds_ratio_haldane"], 10.0)
        self.assertGreater(rd0["odds_ratio_ci95"][0], 1.0)

    def test_clean_report_tables_zero_raw_dicts_and_csv_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            rows = ["grp,arm,outcome,x1,x2,y"]
            for i in range(1, 31):
                grp = ["G1", "G2", "G3"][(i - 1) // 10]
                arm = "Treat" if i <= 15 else "Ctrl"
                outc = "yes" if ((arm == "Treat" and i % 4 != 0) or (arm == "Ctrl" and i % 4 == 0)) else "no"
                x1 = float(i)
                x2 = float((i * 3) % 11 + 1)
                y = 10.0 + (0.0 if grp == "G1" else (12.0 if grp == "G2" else 28.0)) + 0.6 * x1 - 0.4 * x2 + (i % 3) * 0.5
                rows.append(f"{grp},{arm},{outc},{x1:.2f},{x2:.2f},{y:.4f}")
            (inp / "study.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "V61_REPORT_E2E"}), encoding="utf-8")

            r1 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"),
                 "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            spec = {
                "case_id": "V61_REPORT_E2E",
                "study_design": "observational_dataset",
                "dataset_provenance_notes": "Synthetic observational cohort for report formatting check.",
                "cleaning_rules": [{"rule_id": "CR1", "target": "study.csv", "policy": "Retain all 30 complete rows."}],
                "analyses": [
                    {"analysis_id": "D1", "analysis_type": "descriptive", "source_rel": "study.csv", "y_col": "y", "group_col": "grp", "reported_n": 30, "units": {"y": "mg/L"}},
                    {"analysis_id": "G1", "analysis_type": "two_group_comparison", "source_rel": "study.csv", "group_col": "arm", "group_a": "Treat", "group_b": "Ctrl", "y_col": "y", "primary_test": "mann_whitney_u", "sensitivity_iqr": True, "reported_n": 30, "units": {"y": "mg/L"}},
                    {"analysis_id": "M1", "analysis_type": "multi_group_comparison", "source_rel": "study.csv", "group_col": "grp", "y_col": "y", "reported_n": 30, "units": {"y": "mg/L"}},
                    {"analysis_id": "O1", "analysis_type": "ols_regression", "source_rel": "study.csv", "x_cols": ["x1", "x2"], "y_col": "y", "reported_n": 30, "units": {"y": "mg/L"}},
                    {"analysis_id": "B1", "analysis_type": "categorical_chi2", "source_rel": "study.csv", "x_col": "arm", "y_col": "outcome", "group_a": "Treat", "group_b": "Ctrl", "event_level": "yes", "reported_n": 30},
                ],
                "interpretations": [
                    {"claim_id": f"CL{i}", "analysis_id": aid, "conclusion": "{computed_summary}"}
                    for i, aid in enumerate(("D1", "G1", "M1", "O1", "B1"), 1)
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r2 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"),
                 "--input", str(inp), "--index", str(work / "material-index.json"), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            # Every single analysis must have non-empty ci95 in statistical-results.csv
            with (out / "statistical-results.csv").open("r", encoding="utf-8", newline="") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual(len(csv_rows), 5)
            for row in csv_rows:
                self.assertTrue(row["ci95_low"], row)
                self.assertTrue(row["ci95_high"], row)

            rep = (out / "statistical-report.md").read_text(encoding="utf-8")
            self.assertIn("### Executive Results Summary", rep)
            self.assertIn("| Group | n | Mean ± SD | Median [IQR] |", rep)
            self.assertIn("p (Dunn, Holm)", rep)
            self.assertIn("| Term | Estimate | SE (OLS) |", rep)
            self.assertIn("Cook's D max=", rep)
            self.assertIn("AIC=", rep)
            self.assertIn("Woolf 95% CI", rep)
            self.assertIn("statistical associations", rep)
            # Zero raw Python dict dumps & zero 15+ digit floats!
            self.assertNotIn("{'", rep)
            self.assertNotRegex(rep, r"\d+\.\d{12,}")
            for row in csv_rows:
                self.assertIn(f"| {row['analysis_id']} |", rep)

            r3 = subprocess.run([sys.executable, "-B", str(out / "reproduce_stats.py"), str(inp), str(root / "repro")], capture_output=True, text=True)
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            r4 = subprocess.run([sys.executable, "-B", str(out / "verify_stats_analysis.py"), "--output-dir", str(out), "--input-dir", str(inp)], capture_output=True, text=True)
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)


if __name__ == "__main__":
    unittest.main()
