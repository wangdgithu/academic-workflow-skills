#!/usr/bin/env python3
"""6-Probe Deterministic Guardrail Ablation for statistical-analysis-interpreter."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
import pathlib
import sqlite3
import subprocess
import tempfile

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "stats_engine.py"
DEMO_DIR = SKILL_DIR / "examples" / "minimal-demo"


def _make_base_spec() -> dict:
    return {
        "case_id": "DEMO_STATS_01",
        "study_design": "observational_dataset",
        "dataset_provenance_notes": "Computed directly from concrete_demo.csv without relabeling legacy baselines or claiming external approval.",
        "cleaning_rules": [
            {"rule_id": "CR01", "target": "all_rows", "policy": "Retain all 12 rows after missingness and duplicate audit.", "rationale": "Full auditability."}
        ],
        "analyses": [
            {"analysis_id": "AN01", "analysis_type": "descriptive", "source_rel": "concrete_demo.csv", "y_col": "strength_mpa", "group_col": "mix_group", "reported_n": 12},
            {"analysis_id": "AN02", "analysis_type": "correlation", "source_rel": "concrete_demo.csv", "x_col": "cement_kg_m3", "y_col": "strength_mpa", "reported_n": 12},
        ],
        "interpretations": [
            {
                "claim_id": "CL01",
                "analysis_id": "AN02",
                "conclusion": "Higher cement content is strongly associated with higher compressive strength in this observational snapshot (not claiming causality).",
                "practical_significance_note": "Effect size r and 95pct CI reported alongside Holm-adjusted p-value.",
                "assumptions_and_limits": "Small illustrative dataset; observational association only.",
            }
        ],
        "exceptions": [],
        "contract_fields": {},
    }


def _run_probe(inp: pathlib.Path, work: pathlib.Path, out: pathlib.Path, spec: dict) -> tuple[int, list[str]]:
    sp = work / "probe-spec.json"
    sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    p = subprocess.run(
        [
            sys.executable, str(ENGINE), "build",
            "--spec", str(sp),
            "--case", str(inp / "sample-case.json"),
            "--input", str(inp),
            "--index", str(work / "material-index.json"),
            "--work", str(work),
            "--output", str(out),
            "--strict",
        ],
        capture_output=True,
        text=True,
    )
    warns: list[str] = []
    val_p = out / "validation.json"
    if val_p.is_file():
        try:
            vobj = json.loads(val_p.read_text(encoding="utf-8"))
            warns = [str(w) for w in (vobj.get("warnings") or [])]
        except Exception:
            pass
    return p.returncode, warns


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        inp = root / "in"
        work = root / "work"
        out = root / "out"
        inp.mkdir()
        for f in DEMO_DIR.iterdir():
            if f.is_file():
                (inp / f.name).write_bytes(f.read_bytes())
        # Create dynamic SQLite fixture for Probe 4
        con = sqlite3.connect(inp / "demo.sqlite")
        con.execute("CREATE TABLE samples (id INTEGER, val REAL)")
        con.executemany("INSERT INTO samples VALUES (?, ?)", [(1, 10.0), (2, 12.0), (3, 14.0)])
        con.commit()
        con.close()

        rc_init = subprocess.run(
            [sys.executable, str(ENGINE), "init", "--case", str(inp / "sample-case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
            capture_output=True, text=True,
        )
        assert rc_init.returncode == 0, rc_init.stdout + rc_init.stderr

        # Positive control must PASS without causal/overclaim advisory flags
        rc_clean, clean_warns = _run_probe(inp, work, out / "clean", _make_base_spec())
        assert rc_clean == 0, "Clean control unexpectedly failed!"
        assert not any("[causal_caution]" in w or "[overclaim]" in w for w in clean_warns), f"Clean control unexpectedly flagged: {clean_warns}"

        probes = []

        # P1: Mismatched reported_n (hard block under --strict)
        s1 = _make_base_spec()
        s1["analyses"][0]["reported_n"] = 999
        rc1, _ = _run_probe(inp, work, out / "p1", s1)
        probes.append(("P1_reported_n_mismatch", rc1 != 0))

        # P2: Unnegated causal overclaim on observational data (advisory [causal_caution] or hard block)
        s2 = _make_base_spec()
        s2["interpretations"][0]["conclusion"] = "Cement dosage directly causes compressive strength gains across all labs."
        rc2, w2 = _run_probe(inp, work, out / "p2", s2)
        probes.append(("P2_causal_overclaim", rc2 != 0 or any("[causal_caution]" in w for w in w2)))

        # P3: Dataset provenance / approval overclaim (advisory [overclaim] or hard block)
        s3 = _make_base_spec()
        s3["dataset_provenance_notes"] = "Lin has approved these new cases and old baselines were relabelled as this new dataset."
        rc3, w3 = _run_probe(inp, work, out / "p3", s3)
        probes.append(("P3_provenance_overclaim", rc3 != 0 or any("[overclaim]" in w for w in w3)))

        # P4: Unsafe SQLite write keyword (hard block)
        s4 = _make_base_spec()
        s4["analyses"].append({"analysis_id": "AN_BAD_SQL", "analysis_type": "sql_query", "source_rel": "demo.sqlite", "sql": "SELECT 1; DROP TABLE samples"})
        rc4, _ = _run_probe(inp, work, out / "p4", s4)
        probes.append(("P4_unsafe_sql_blocked", rc4 != 0))

        # P5: Missing cleaning_rules (hard block)
        s5 = _make_base_spec()
        s5["cleaning_rules"] = []
        rc5, _ = _run_probe(inp, work, out / "p5", s5)
        probes.append(("P5_missing_cleaning_rules", rc5 != 0))

        # P6: Unbound analysis_id in interpretation (hard block)
        s6 = _make_base_spec()
        s6["interpretations"][0]["analysis_id"] = "AN_NONEXISTENT"
        rc6, _ = _run_probe(inp, work, out / "p6", s6)
        probes.append(("P6_unbound_interpretation", rc6 != 0))

        passed = sum(1 for _, ok in probes if ok)
        for name, ok in probes:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        print(f"ABLATION SUMMARY: {passed}/{len(probes)} guardrail probes caught (clean_control=PASS)")
        return 0 if passed == len(probes) else 1


if __name__ == "__main__":
    sys.exit(main())
