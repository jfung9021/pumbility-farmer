"""Fit the four Phoenix 2 cohorts for one scoring target from pinned local data."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from official_scoring_sources import load_official_scoring_manifest
from production_tiers import (MODES, cohort, load_context, model_code_identity,
                              training_predictor, validate_fit)
from scripts.build_local_recommendations import _read_snapshot
from scripts.build_local_sss_tiers import _write
from sss_scoring_model import fit_target_model

PRIVATE = ROOT / ".local-data/piu-scores/phoenix2/tiers/fits"


def inputs():
    snapshot = _read_snapshot()
    manifest = load_official_scoring_manifest(current_charts=snapshot["charts"])
    return load_context(snapshot, manifest)


def build_fits(goal):
    prepared = inputs()[-1]
    code = model_code_identity()
    report = []
    for source in ("official", "submitted"):
        for mode, _ in MODES:
            boards, identity = cohort(prepared, goal, source, mode)
            out = PRIVATE / goal / f"{source}-{mode.lower()}-fit.json"
            cached = json.loads(out.read_bytes()) if out.exists() else None
            reuse = bool(cached and cached.get("identity") == identity and cached.get("modelCode") == code)
            print(json.dumps({"goal": goal, "source": source, "mode": mode, "reused": reuse}), flush=True)
            if reuse:
                fit = cached["fit"]
            else:
                target = identity["target"]
                fit = fit_target_model(boards, score_target=target, bootstrap_samples=identity["samples"],
                    seed=identity["seed"], general_predictor=training_predictor(target) if source == "official" else None)
                if source == "official":
                    fit["diagnostics"]["generalBenchmarkPolicy"] = {"method": "training-only-General-additive-score-cost",
                        "logisticScoreScale": 10000, "scaleSelection": "fixed-before-holdout", "heldoutRecordsUsedInFit": False}
                else:
                    fit["diagnostics"]["validation"]["generalTargetBenchmarkReason"] = (
                        "The submitted General profile has no equivalent training-only target predictor.")
            validate_fit(fit, identity)
            if not reuse:
                _write(out, {"identity": identity, "modelCode": code, "fit": fit})
            report.append({"goal": goal, "source": source, "mode": mode, "identity": identity, "reused": reuse})
    _write(PRIVATE / goal / "fit-report.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goal", choices=["sss", "sssplus"], required=True)
    build_fits(parser.parse_args().goal)
