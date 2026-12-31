"""Build and verify a Phoenix 2 candidate in isolation from every existing release."""
from __future__ import annotations

import argparse
import hashlib
import os
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from official_scoring_sources import (_capture_object, publish_official_scoring_manifest,
                                      scoring_target_charts, _atomic_json)
from official_scores import (OFFICIAL_HISTORY_MINIMUM_LEVELS, normalize_official_board,
                             validate_official_snapshot)
from phoenix2_sync import SNAPSHOT_SCHEMA_VERSION, sanitize_snapshot
from piu_misgrade_analyzer import load_snapshot
from pumbility_contract import require_current_tiers
from scripts.capture_private_score_snapshot import validate_snapshot_directory


class CandidateStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def path(self, key):
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Artifact is outside the candidate generation.")
        return path

    def put_bytes(self, key, body, **_):
        path = self.path(key)
        path.parent.mkdir(exist_ok=True, parents=True)
        temp = path.with_suffix(".tmp")
        temp.write_bytes(body)
        temp.replace(path)

    def get_bytes(self, key):
        path = self.path(key)
        return path.read_bytes() if path.is_file() else None

    def get_json(self, key):
        body = self.get_bytes(key)
        return json.loads(body) if body is not None else None

    def put_json_batch(self, artifacts):
        # Serialize local shard creation so path validation never races mkdir on Windows.
        for key, artifact in artifacts.items():
            self.put_json(key, artifact)

    def put_json(self, key, obj, **_):
        _atomic_json(self.path(key), obj)


def validate_receipt(run: Path):
    receipt = json.loads((run / "capture.json").read_bytes())
    if receipt["runId"] != run.name or receipt["mix"] != "Phoenix2":
        raise ValueError("Capture identity mismatch")
    expected = {"charts.json", "songs.json", "boards.json", "rise.json",
                *(f"piu-scores/phoenix2/current/{name}" for name in
                  ("snapshot_manifest.json", "scores.jsonl.gz", "players.json", "charts.json"))}
    if not expected.issubset(receipt["files"]) or not any(
            name.startswith("piu-scores/pro-modes/current/") for name in receipt["files"]):
        raise ValueError("Missing source files in fresh capture")
    for name, digest in receipt["files"].items():
        path = (run / name).resolve()
        if not path.is_relative_to(run) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Fresh capture changed since completion")
    return receipt


def submitted_snapshot(run):
    current = run / "piu-scores/phoenix2/current"
    identity = validate_snapshot_directory(current, mix="phoenix2")
    players, charts, scores = load_snapshot(current, mix="phoenix2")
    # Debut is display metadata for playable charts. Recover it from this
    # run's unabridged catalog when the submitting client stripped the field.
    catalog = json.loads((run / "charts.json").read_bytes())
    origins = {row["id"]: row["originalMix"] for row in catalog if row["mix"] == "Phoenix2"}
    if len(origins) != len(catalog) or set(origins) != {row["id"] for row in charts}:
        raise ValueError("Submitted chart set differs from this run's Phoenix 2 catalog.")
    charts = [{**row, "originalMix": origins[row["id"]]} for row in charts]
    return sanitize_snapshot({"schemaVersion": SNAPSHOT_SCHEMA_VERSION, "mix": "Phoenix2",
                              "generatedAtUtc": identity["captureCompletedAtUtc"],
                              "players": players, "charts": charts, "scores": scores}, mix="phoenix2")


def prepare_official(run, data):
    charts = json.loads((run / "charts.json").read_bytes())
    rows = json.loads((run / "boards.json").read_bytes())
    targets = scoring_target_charts(charts)
    dates = {row["asOf"] for row in rows.values() if row["asOf"]}
    if len(dates) != 1 or set(rows) != set(targets):
        raise ValueError("Official boards are incomplete or from different weeks")
    date = dates.pop()
    fetched = max(row["fetchedAtUtc"] for row in rows.values())
    capture = _capture_object("Phoenix2", charts, targets, rows, date, fetched)
    manifest = publish_official_scoring_manifest({"Phoenix2": capture},
                                                 data / "official/scoring/phoenix2/manifest.json")
    boards = []
    for cid, row in sorted(rows.items()):
        board = normalize_official_board(cid, {"asOf": date,
            "data": [{**entry, "player": entry} for entry in row["entries"]]})
        if row["status"] == "not-mirrored":
            board["boardStatus"] = "unmirrored"
        boards.append(board)
    snapshot = validate_official_snapshot({
        "schemaVersion": 1, "source": "piuscores-official", "mix": "Phoenix2",
        "asOf": date, "fetchedAtUtc": fetched, "boards": boards,
        "historyMinimumLevels": OFFICIAL_HISTORY_MINIMUM_LEVELS,
    }, charts)
    _atomic_json(data / "official/phoenix2/current.json", snapshot)
    return manifest, snapshot


def build_tiers(run, candidate):
    from piu_recommendations import build_combined_chart_results
    from production_tiers import (TierAnalysisPending, build_retained_hosted_tiers, validate_public_tiers,
                                  resume_tier_generation, PREFIX, PHASE_INPUT_NAMES)
    data = candidate / "piu-scores"
    store = CandidateStore(candidate / "objects")
    manifest, official = prepare_official(run, data)
    snapshot = submitted_snapshot(run)
    print("Building chart estimates", len(snapshot["scores"]), "submitted scores", flush=True)
    records, _, metadata = build_combined_chart_results(snapshot)
    arguments = dict(official_scoring_manifest=manifest, official_snapshot=official,
                     cross_level_clearing=True, midpoint_compression=True,
                     hybrid_lower_tiers=True, average_pumbility=True)
    generation = None
    def stage(name):
        print("Building", name, flush=True)

    for _ in range(512):
        try:
            state = (store.get_json(PREFIX + "generations/" + generation + "/state.json")
                     if generation else None)
            if state and set(state.get("phaseInputs", {})) == set(PHASE_INPUT_NAMES):
                compact = resume_tier_generation(store, generation, generated_at_utc=official["fetchedAtUtc"],
                                                  on_stage_start=stage)
            else:
                compact = build_retained_hosted_tiers(records, metadata, snapshot, store=store,
                    generated_at_utc=official["fetchedAtUtc"], arguments=arguments, on_stage_start=stage)
        except TierAnalysisPending as pending:
            generation = pending.generation
            print("Checkpoint", pending.stage, pending.progress_ordinal, flush=True)
            continue
        if (compact.get("schemaVersion") != 162
                or compact["summary"]["method"].get("finalAveragePumbility", {}).get("aggregation") != "average"):
            raise ValueError("Production tiers require the final Scoring and Clearing average.")
        validate_public_tiers(compact)
        require_current_tiers(compact)
        _atomic_json(candidate / "compact.json", compact)
        return
    raise RuntimeError("Tier pipeline exceeded its expected number of phases")


def build_support(run, candidate):
    """Use only the newly downloaded rows to derive independent local artifacts."""
    import shutil
    import subprocess
    from official_player_comparison import (build_official_comparison, write_comparison_artifacts,
                                            MINIMUM_OFFICIAL_SCORES)
    data = candidate / "piu-scores"
    submitted = data / "phoenix2/current"
    source = run / "piu-scores/phoenix2/current"
    validate_snapshot_directory(source, mix="phoenix2")
    submitted.mkdir(parents=True, exist_ok=True)
    for name in ("snapshot_manifest.json", "scores.jsonl.gz", "players.json", "charts.json"):
        shutil.copyfile(source / name, submitted / name)
    for name in ("charts.json", "songs.json"):
        shutil.copyfile(run / name, data / "phoenix2" / name)

    def invoke(script, *args):
        subprocess.run([sys.executable, "-B", ROOT / script, *args], cwd=ROOT, check=True)

    invoke("piu_misgrade_analyzer.py", "cache", "--mix", "phoenix2", "--raw-dir", submitted,
           "--output-dir", data / "phoenix2/analysis")
    manifest, _ = prepare_official(run, data)
    if (ROOT / "scripts/build_best_four.py").is_file():
        from scripts.build_best_four import build, SELECTION
        selected = [c["chartId"] for c in json.loads(SELECTION.read_bytes())]
        best = build(manifest, selected)
        _atomic_json(candidate / "overall-scoring/best-four.json", best)
        print("Best Four", len(best["rows"]), flush=True)
    metadata = json.loads((submitted / "charts.json").read_bytes())
    songs = json.loads((run / "songs.json").read_bytes())
    for policy in (None, "focal-v1"):
        index, profiles = build_official_comparison(manifest, chart_metadata=metadata, songs=songs,
                                                    bpm_policy=policy)
        path = data / "official/comparison/current"
        write_comparison_artifacts(index, profiles, path / policy if policy else path)
        print("Comparison", policy, len(index["charts"]), "charts",
              sum(p["recordedScoreCount"] >= MINIMUM_OFFICIAL_SCORES for p in index["players"]),
              "eligible players", flush=True)
        del index, profiles
    invoke("scripts/analyze_grade_transitions.py", "--offline", "--baseline", "sssplus",
           "--phoenix2-dir", submitted, "--private-dir", candidate / "grade-transition-analysis",
           "--output-dir", candidate / "reports/grade-transitions")


def build_pro(run, candidate):
    import shutil
    from scripts.build_pro_pumbility import build_local
    from scripts.capture_pro_pumbility import same_instant
    data = candidate / "piu-scores"
    official = data / "official/phoenix2/current.json"
    pro = data / "pro-modes/current"
    pro.mkdir(exist_ok=True, parents=True)
    for name in ("snapshot.json", "profiles.json"):
        shutil.copyfile(run / "piu-scores/pro-modes/current" / name, pro / name)
    if not same_instant(json.loads((pro / "snapshot.json").read_bytes())["snapshotAt"],
                        json.loads(official.read_bytes())["asOf"]):
        raise ValueError("Mismatched Pro and scoring dates")
    if not build_local(pro)["players"]:
        raise ValueError("No Pro recommendations generated")


def build_event(run, candidate):
    import shutil
    from scripts.build_phoenix2_event_scoring import main as event
    data = candidate / "piu-scores"
    official = data / "official/phoenix2/current.json"
    event_dir = data / "phoenix2-event"
    event_dir.mkdir(exist_ok=True)
    shutil.copyfile(run / "rise.json", event_dir / "rise.json")
    for stage in ("capture", "build"):
        event(["--stage", stage, "--root", str(event_dir), "--allow-provisional-preview",
               "--catalog", str(run / "charts.json"), "--rise-catalog", str(run / "rise.json"),
               "--official", str(official), "--submitted", str(data / "phoenix2/current")])


def finish_generation(run, candidate):
    """Check all candidate pointers and rebuild private readers from their matching tier archive."""
    from analysis_runtime import current_snapshot_path, latest_blob_path
    from pumbility_contract import (combined_tier_blob_path, official_tier_snapshot_path,
                                    official_scoring_manifest_path)
    from piu_recommendations import public_player_key
    from production_tiers import PREFIX, digest, validate_public_tiers
    from scripts.build_local_skill_radar import build as radar
    from tier_pipeline_checkpoints import read_checkpoint
    from tier_scores import build_local_tier_score_artifact
    data = candidate / "piu-scores"
    store = CandidateStore(candidate / "objects")
    compact = json.loads((candidate / "compact.json").read_bytes())
    validate_public_tiers(compact)
    require_current_tiers(compact)
    publication = compact["summary"]["method"]["productionTierPublication"]
    state = store.get_json(PREFIX + "generations/" + digest(publication["inputs"]) + "/state.json")
    if (not state or state.get("ready", {}).get("payloadSha256") != digest(compact)
            or state["archive"]["path"] != publication["fullArtifactPath"]
            or state["archive"]["payloadSha256"] != publication["fullArtifactSha256"]):
        raise ValueError("Unverified tier generation")
    snapshot = submitted_snapshot(run)
    if publication["inputs"]["phoenix2"] != digest(snapshot):
        raise ValueError("Submitted scores changed after fitting")
    official = json.loads((data / "official/phoenix2/current.json").read_bytes())
    stamp = official["fetchedAtUtc"]
    recs = json.loads((data / "recommendations/verification.json").read_bytes())
    if (not recs["allPlayerDirectBuildParity"] or recs["generatedAtUtc"] != stamp
            or compact["generatedAtUtc"] != stamp or recs["submittedAtUtc"] != snapshot["generatedAtUtc"]):
        raise ValueError("Mismatched tier and recommendation generations")
    for name in ("snapshot_manifest.json", "charts.json", "players.json", "scores.jsonl.gz"):
        rel = Path("piu-scores/phoenix2/current") / name
        if (candidate / rel).read_bytes() != (run / rel).read_bytes():
            raise ValueError("Staged submitted inputs changed")
    manifest_path = data / "official/scoring/phoenix2/manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    from official_scoring_sources import canonical_scoring_manifest_sha256, load_official_scoring_manifest
    if canonical_scoring_manifest_sha256(load_official_scoring_manifest(manifest_path)) != publication["inputs"]["officialManifest"]:
        raise ValueError("Official scoring evidence changed after fitting")
    ref = manifest["captures"]["Phoenix2"]["path"]
    store.put_bytes(official_scoring_manifest_path().rsplit("/", 1)[0] + "/" + ref,
                    (manifest_path.parent / ref).read_bytes())
    store.put_json(official_scoring_manifest_path(), manifest)
    store.put_json(official_tier_snapshot_path(), official)
    store.put_json(combined_tier_blob_path(), compact)
    store.put_json(current_snapshot_path(), snapshot)
    raw_path = data / "phoenix2/analysis/web_results.json"
    raw = json.loads(raw_path.read_bytes())
    raw["generatedAtUtc"] = raw["summary"]["generatedAtUtc"] = stamp
    store.put_json(latest_blob_path(), raw)
    _atomic_json(raw_path, raw)
    _atomic_json(data / "phoenix2/analysis/analysis_summary.json", raw["summary"])
    reference = state["archive"]
    full = read_checkpoint(store, reference, stage=reference["stage"], identity=reference["identity"])
    require_current_tiers(full)
    tiers = data / "phoenix2/tiers/analysis/web_results.json"
    _atomic_json(tiers, full)
    scores = build_local_tier_score_artifact(snapshot, full, public_player_key)
    _atomic_json(data / "recommendations/tier-scores.json", scores)
    del scores, snapshot, full
    for policy in (None, "focal-v1"):
        report = radar(ROOT, data / "skill-radar", data_root=data, tiers_path=tiers, bpm_policy=policy)
        print("Radar", policy, len(report["players"]), report["ratedSuggestions"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--stage", choices=("tiers", "finish", "pro", "event", "support", "verify-capture"), default="tiers")
    parser.add_argument("--overlap-capture", action="store_true",
                        help="Allow isolated tier computation while same-run Pro data is in flight.")
    args = parser.parse_args()
    if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{12}", args.run_id):
        parser.error("Use the run ID printed by pull_phoenix2.py")
    run = (Path(os.environ.get("PIU_REBUILD_ROOT", ROOT / ".local-data/phoenix2-rebuild")) / args.run_id).resolve(strict=True)
    candidate = ROOT / ".local-data/phoenix2-candidates" / args.run_id
    if not args.overlap_capture or args.stage not in {"tiers", "support"}:
        validate_receipt(run)
    if args.stage == "tiers":
        build_tiers(run, candidate)
    if args.stage == "support":
        build_support(run, candidate)
    if args.stage == "pro":
        build_pro(run, candidate)
    if args.stage == "event":
        build_event(run, candidate)
    if args.stage == "finish":
        finish_generation(run, candidate)
    print("Completed", args.stage)


if __name__ == "__main__":
    main()
