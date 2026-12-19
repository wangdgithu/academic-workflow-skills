#!/usr/bin/env python3
"""v7.0 upgrade tests for statistical-analysis-interpreter:
1. Automatic sensitivity_deduplicated side-by-side comparison on Concrete/Iris-like datasets with exact duplicates
2. OLS Ramsey RESET-2 nonlinearity diagnostic, Cook's D > 4/n influential-row refit sensitivity, HC3 95% CI rendering
3. SQLite PRAGMA table_info schema capture & unit-audit provenance
4. Runtime environment / random seed provenance + 7-pillar report audit + reproduce_stats.py exact recomputation
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import csv
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "stats_engine.py"


class TestStatsV7Upgrades(unittest.TestCase):
    def test_concrete_nonlinear_duplicates_influential_and_sqlite_schema_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()

            # Build Concrete-like CSV with strong quadratic curvature, 4 exact duplicate rows, and 1 extreme influential point
            rows = []
            for i in range(1, 51):
                cement = 150.0 + i * 7.5
                age = float((i % 10) * 10 + 7)
                # Nonlinear curvature in age + linear cement effect
                strength = 12.0 + 0.08 * cement + 0.65 * age - 0.0055 * (age ** 2) + ((i % 5) - 2) * 0.4
                rows.append({"cement": f"{cement:.2f}", "age": f"{age:.1f}", "strength": f"{strength:.3f}"})
            # Inject 1 extreme high-leverage outlier (triggers Cook's D > 4/n)
            rows.append({"cement": "650.00", "age": "140.0", "strength": "5.000"})
            # Append 4 exact duplicates
            rows.extend([dict(rows[0]), dict(rows[1]), dict(rows[2]), dict(rows[3])])

            with (inp / "concrete.csv").open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["cement", "age", "strength"])
                w.writeheader()
                w.writerows(rows)

            # Build Wine-like SQLite DB with integer cultivar codes 1,2,3 and 1 exact duplicate row
            db_p = inp / "wine.sqlite"
            con = sqlite3.connect(str(db_p))
            con.execute("CREATE TABLE wine_obs (cultivar INTEGER NOT NULL, alcohol REAL, malic REAL)")
            wine_rows = []
            for cls_id, base_alc in ((1, 13.7), (2, 12.2), (3, 13.1)):
                for k in range(10):
                    wine_rows.append((cls_id, round(base_alc + (k - 4.5) * 0.12, 3), round(1.8 + cls_id * 0.4 + k * 0.05, 3)))
            wine_rows.append(wine_rows[0])  # 1 exact duplicate
            con.executemany("INSERT INTO wine_obs VALUES (?, ?, ?)", wine_rows)
            con.commit()
            con.close()

            (inp / "case.json").write_text(json.dumps({"case_id": "STATS_V7_CONCRETE_WINE"}), encoding="utf-8")

            r_init = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            digest = (work / "corpus-digest.md").read_text(encoding="utf-8")
            self.assertIn("PRAGMA table_info", digest)
            self.assertIn("`cultivar`:INTEGER", digest)
            self.assertIn("`alcohol`:REAL", digest)

            spec = {
                "case_id": "STATS_V7_CONCRETE_WINE",
                "study_design": "observational_dataset",
                "dataset_provenance_notes": "Concrete CSV + Wine SQLite validation fixture.",
                "cleaning_rules": [{"rule_id": "CR1", "target": "concrete.csv", "policy": "Retain full rows; run automatic duplicate and Cook's D sensitivity."}],
                "analyses": [
                    {
                        "analysis_id": "OLS1",
                        "analysis_type": "ols_regression",
                        "source_rel": "concrete.csv",
                        "x_cols": ["cement", "age"],
                        "y_col": "strength",
                        "reported_n": len(rows),
                        "units": {"cement": "kg/m^3", "strength": "MPa"},
                        "family_id": "primary",
                    },
                    {
                        "analysis_id": "MG1",
                        "analysis_type": "multi_group_comparison",
                        "source_rel": "wine.sqlite",
                        "table_name": "wine_obs",
                        "group_col": "cultivar",
                        "y_col": "alcohol",
                        "reported_n": len(wine_rows),
                        "units": {"alcohol": "% vol"},
                        "family_id": "primary",
                    },
                ],
                "interpretations": [
                    {"claim_id": "CL1", "analysis_id": "OLS1", "conclusion": "{computed_summary}"},
                    {"claim_id": "CL2", "analysis_id": "MG1", "conclusion": "{computed_summary}"},
                ],
                "exceptions": [],
                "contract_fields": {},
            }
            sp = work / "stats-spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--spec", str(sp), "--index", str(work / "material-index.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            by_id = {x["analysis_id"]: x for x in res["statistical_results"]}

            # 1. Exact duplicate sensitivity populated for BOTH OLS1 (4 dups) and MG1 (1 dup)
            self.assertEqual(by_id["OLS1"]["sensitivity_deduplicated"]["duplicates_removed"], 4)
            self.assertEqual(by_id["MG1"]["sensitivity_deduplicated"]["duplicates_removed"], 1)

            # 2. Ramsey RESET-2 detected curvature & Cook's D > 4/n influential refit populated!
            rst = by_id["OLS1"]["reset_nonlinearity"]
            self.assertIsNotNone(rst)
            self.assertTrue(rst["nonlinear_alpha05"])
            inf = by_id["OLS1"]["sensitivity_without_influential"]
            self.assertIsNotNone(inf)
            self.assertGreaterEqual(inf["influential_excluded"], 1)

            # 3. Report renders HC3 95% CI, RESET, duplicate/influential sensitivity, 7-pillar table, SQLite schema, & chart rationale
            md = (out / "statistical-report.md").read_text(encoding="utf-8")
            self.assertIn("95% CI (HC3)", md)
            self.assertIn("Ramsey RESET-2", md)
            self.assertIn("Exact-duplicate sensitivity", md)
            self.assertIn("influential-row sensitivity", md)
            self.assertIn("Seven-Pillar Quality", md)
            self.assertIn("SQLite Schema Types", md)
            self.assertIn("Chart-Selection Rationale", md)

            # 4. Provenance includes runtime_environment, sqlite_schemas, declared_units & unspecified_unit_fields ('age')
            prov = json.loads((out / "data-provenance-audit.json").read_text(encoding="utf-8"))
            self.assertIn("python_version", prov["runtime_environment"])
            self.assertEqual(prov["runtime_environment"]["random_seed"], 20260401)
            self.assertIn("wine.sqlite", prov["sqlite_schemas"])
            self.assertIn("age", prov["unspecified_unit_fields"])

            # 5. reproduce_stats.py matches exact snapshot 100%!
            r_rep = subprocess.run(
                [sys.executable, "-B", str(out / "reproduce_stats.py"), str(inp), str(root / "recomp")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_rep.returncode, 0, r_rep.stdout + r_rep.stderr)


if __name__ == "__main__":
    unittest.main()
