"""Build both Phoenix 2 modes and apply the final tier widths from pinned scores."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from official_scoring_sources import load_official_scoring_manifest
from piu_recommendations import build_scoring_tier_results
from production_tiers import FINISH_STAGES, MODES, _finish_stage, cohort, model_code_identity, validate_fit
from pumbility_contract import require_current_tiers
from scoring_percentile import build_production_tier_payload
from scripts.build_local_configurable_fits import PRIVATE, inputs, build_fits
from scripts.build_local_recommendations import _read_snapshot
from scripts.build_local_sss_tiers import _write
from sss_scoring import payload_sha256


def rebuild_general():
    snapshot = _read_snapshot()
    records, metadata = build_scoring_tier_results(snapshot)
    manifest = load_official_scoring_manifest(current_charts=snapshot["charts"])
    general = build_production_tier_payload(records, metadata, snapshot,
        official_scoring_manifest=manifest, cross_level_clearing=True, hybrid_lower_tiers=True,
        midpoint_compression=True, average_pumbility=True)
    _write(PRIVATE / "general-baseline.json", general)
    _write(PRIVATE / "general-inputs.json", {"phoenix2": payload_sha256(snapshot),
        "officialManifest": manifest["_manifestSha256"], "general": payload_sha256(general)})


def saved_generation():
    context = inputs()
    snapshot, _, official, prepared = context
    general = json.loads((PRIVATE / "general-baseline.json").read_bytes())
    require_current_tiers(general)
    if json.loads((PRIVATE / "general-inputs.json").read_bytes()) != {
            "phoenix2": payload_sha256(snapshot), "officialManifest": official["manifestSha256"],
            "general": payload_sha256(general)}:
        raise ValueError("General inputs changed. Rebuild General before fitting tier widths.")
    fits, identities = {}, []
    for goal in ("sss", "sssplus"):
        fits[goal] = {}
        for source in ("official", "submitted"):
            fits[goal][source] = {}
            for mode, _ in MODES:
                cached = json.loads((PRIVATE / goal / f"{source}-{mode.lower()}-fit.json").read_bytes())
                _, expected = cohort(prepared, goal, source, mode)
                if cached["identity"] != expected or cached.get("modelCode") != model_code_identity():
                    raise ValueError("A target fit differs from the current Phoenix 2 inputs or model.")
                validate_fit(cached["fit"], expected)
                fits[goal][source][mode] = cached["fit"]
                identities.append({"goal": goal, "source": source, "mode": mode, "identity": expected})
    return general, context, fits, identities


def finish():
    candidate, context, fits, identities = saved_generation()
    created = datetime.now(timezone.utc).isoformat()
    for stage in FINISH_STAGES[:FINISH_STAGES.index("source-aware") + 1]:
        candidate = _finish_stage(stage, candidate, context, fits, identities, created)
    output = PRIVATE.parent / "experiments/source-aware-width/web_results.json"
    _write(output, candidate)
    _write(PRIVATE / "provenance.json", candidate["summary"]["method"]["sourceAwareTiers"]["sourcePolicy"])
    print(json.dumps({"schema": candidate["schemaVersion"], "output": str(output)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=["general", "finish", "all"], default="all")
    stage = parser.parse_args().stage
    if stage in ("general", "all"):
        rebuild_general()
    if stage == "all":
        for goal in ("sss", "sssplus"):
            build_fits(goal)
    if stage in ("finish", "all"):
        finish()
