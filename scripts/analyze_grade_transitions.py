#!/usr/bin/env python3
"""Cache-only submitted SSS grade/count analysis with validated private stages."""
from __future__ import annotations

import argparse
import gc
import gzip
import hashlib
import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from grade_transition_analysis import analyze_transitions
from grade_transition_report import (
    render_csv, render_median_csv, render_median_tables, render_report, render_sensitivity_csv,
)
from grade_transitions import prepare_evidence


INPUT_FILES = ("charts.json", "players.json", "scores.jsonl.gz")
CODE_FILES = (
    "grade_transitions.py", "grade_transition_analysis.py", "grade_transition_report.py",
    "scripts/analyze_grade_transitions.py", "phoenix2_pumbility.py",
)
CONFIGURATION = {
    "version": 2, "minimumSubmittedScores": 200,
    "submittedCountScope": "account-wide-current-Singles-and-Doubles-all-levels",
    "minimumReferenceSssCharts": 10, "maximumNextLevelSssCharts": 4,
    "sssThreshold": 990000, "rankPosition": 10,
    "baselineLevels": list(range(16, 24)), "offsets": list(range(1, 6)),
    "mergePolicy": "same-account-current-chart-maximum-phoenix2-v2",
    "fallback": "recorded-clear-count-per-player-folder-with-fewer-than-ten-scores",
    "quantile": "empirical-inverse-cdf", "bootstrap": "global-eligible-account-multiplicity-v1",
}


def _configuration(args: argparse.Namespace) -> dict:
    return {**CONFIGURATION, "baselineGrade": "SSS+" if args.baseline == "sssplus" else "SSS",
            "minimumSubmittedScores": args.minimum_scores,
            "rankPosition": args.rank_position,
            "fallback": f"recorded-clear-count-per-player-folder-with-fewer-than-{args.rank_position}-scores",
            "sssThreshold": 995000 if args.baseline == "sssplus" else 990000,
            "cohortRule": args.cohort_rule,
            "minimumReferenceSssCharts": 5 if args.cohort_rule == "highest-five" else 10,
            "assignmentScope": "all-current-same-mode-levels" if args.cohort_rule == "highest-five" else "reference-and-next-level",
            "seed": args.seed, "bootstrapSamples": args.bootstrap_samples}


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _path_label(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


def _progress(stage: str, **fields: Any) -> None:
    print(json.dumps({"stage": stage, **fields}, sort_keys=True), flush=True)


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        stream.write(text)
    os.replace(temporary, path)


def _atomic_json(path: Path, value: Any) -> None:
    _atomic_text(path, json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                                  allow_nan=False) + "\n")


def _atomic_gzip_lines(path: Path, values: Iterable[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", compresslevel=1, fileobj=raw, mtime=0) as zipped:
            with io.TextIOWrapper(zipped, encoding="utf-8", newline="\n") as stream:
                for value in values:
                    stream.write(_canonical(value).decode("utf-8") + "\n")
    os.replace(temporary, path)


def _read_json(path: Path) -> Any:
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def _score_rows(path: Path) -> Iterable[dict]:
    with gzip.open(path, "rt", encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("Submitted score rows must be JSON objects.")
                yield row


def _input_context(args: argparse.Namespace) -> tuple[dict, list]:
    captures, inputs = {}, {}
    name, directory = "phoenix2", args.phoenix2_dir
    manifest_path = directory / "snapshot_manifest.json"
    manifest = _read_json(manifest_path)
    if manifest.get("mix") != "Phoenix2":
        raise ValueError("Submitted manifest must identify Phoenix 2.")
    checksums = manifest.get("checksums", {})
    source_files = {}
    for filename in INPUT_FILES:
        path = directory / filename
        actual = _file_hash(path)
        if checksums.get(filename) != actual:
            raise ValueError(f"Submitted checksum mismatch: {name}/{filename}.")
        source_files[filename] = {"path": _path_label(path), "sha256": actual}
    inputs[name] = {"files": source_files, "manifestSha256": _file_hash(manifest_path)}
    captures[name] = manifest
    catalog = _read_json(args.catalog)
    if not isinstance(catalog, list):
        raise ValueError("The current catalog must be a JSON list of chart objects.")
    context = {
        "submittedCaptures": captures, "submittedInputs": inputs,
        "catalog": {"path": _path_label(args.catalog), "sha256": _file_hash(args.catalog),
                    "semanticSha256": _digest(catalog), "charts": len(catalog)},
        "codeHashes": {name: _file_hash(ROOT / name) for name in CODE_FILES},
        "performanceSource": "PIUScores submitted successful records only",
    }
    return context, catalog


def _prepare_identity(context: dict) -> str:
    return _digest({"provenance": context, "preparation": CONFIGURATION})


def _load_snapshot(directory: Path) -> dict:
    charts = _read_json(directory / "charts.json")
    if not isinstance(charts, list):
        raise ValueError("Submitted charts.json must be a list.")
    return {"charts": charts, "scores": _score_rows(directory / "scores.jsonl.gz")}


def _prepared_valid(private_dir: Path, identity: str) -> bool:
    marker = private_dir / "prepared.json"
    if not marker.exists():
        return False
    saved = _read_json(marker)
    if saved.get("identity") != identity:
        return False
    for kind in ("metadata", "records"):
        entry = saved[kind]
        path = private_dir / entry["file"]
        if not path.exists() or _file_hash(path) != entry["sha256"]:
            return False
    return True


def _prepare(args: argparse.Namespace, context: dict, catalog: list, identity: str) -> None:
    if _prepared_valid(args.private_dir, identity):
        _progress("prepare-reused", identity=identity)
        return
    _progress("prepare-start")
    prepared = prepare_evidence(_load_snapshot(args.phoenix2_dir), catalog)
    metadata = args.private_dir / "primary.metadata.json"
    records = args.private_dir / "primary.records.jsonl.gz"
    _atomic_json(metadata, {"catalog": prepared["catalog"], "diagnostics": prepared["diagnostics"]})
    _atomic_gzip_lines(records, (prepared["records"][key] for key in sorted(prepared["records"])))
    _atomic_json(args.private_dir / "prepared.json", {
        "identity": identity,
        "provenance": context,
        "metadata": {"file": metadata.name, "sha256": _file_hash(metadata)},
        "records": {"file": records.name, "sha256": _file_hash(records)},
    })
    _progress("prepare-complete", distinctRecords=len(prepared["records"]))


def _read_prepared(private_dir: Path) -> dict:
    metadata = _read_json(private_dir / "primary.metadata.json")
    records = {}
    for record in _score_rows(private_dir / "primary.records.jsonl.gz"):
        records[record["playerId"], record["chartId"]] = record
    return {**metadata, "records": records}


def _public(run: dict) -> dict:
    return {key: value for key, value in run.items() if not key.startswith("_")}


def _cohort_members(run: dict) -> dict:
    return {(c["mode"], c["baselineLevel"]): set(c["playerIds"])
            for c in run["_private"]["cohorts"]}


def _attach_sensitivities(primary: dict, sensitivities: dict) -> None:
    members = _cohort_members(primary)
    for cell in primary["cells"]:
        cell["sensitivitySummary"] = {}
    for name, run in sensitivities.items():
        other_members = _cohort_members(run)
        lookup = {(c["mode"], c["baselineLevel"], c["offset"]): c for c in run["cells"]}
        for cell in primary["cells"]:
            other = lookup[cell["mode"], cell["baselineLevel"], cell["offset"]]
            left = members[cell["mode"], cell["baselineLevel"]]
            right = other_members[cell["mode"], cell["baselineLevel"]]
            grade_delta = {}
            for grade, probability in cell["gradeProbabilities"].items():
                alternative = other["gradeProbabilities"].get(grade)
                grade_delta[grade] = alternative - probability if alternative is not None and probability is not None else None
            cell["sensitivitySummary"][name] = {
                "cohortPlayersDelta": other["cohortPlayers"] - cell["cohortPlayers"],
                "gradeResultPlayersDelta": other["gradeResultPlayers"] - cell["gradeResultPlayers"],
                "clearCountResultPlayersDelta": other["clearCountResultPlayers"] - cell["clearCountResultPlayers"],
                "sharedCohortPlayers": len(left & right), "joinedCohortPlayers": len(right - left),
                "leftCohortPlayers": len(left - right), "modalGrades": other["modalGrades"],
                "medianGrade": other["medianGrade"], "medianClearCount": other["medianClearCount"],
                "gradeProbabilityDelta": grade_delta,
            }


def _analyze(args: argparse.Namespace, context: dict, identity: str) -> dict:
    cache = args.private_dir / "analysis.json.gz"
    if cache.exists():
        with gzip.open(cache, "rt", encoding="utf-8") as stream:
            saved = json.load(stream)
        if saved.get("identity") == identity and saved.get("payloadSha256") == _digest(saved["payload"]):
            _progress("analysis-reused", identity=identity)
            return saved["payload"]
    prepared = _read_prepared(args.private_dir)
    configuration = _configuration(args)
    kwargs = {"bootstrap_samples": args.bootstrap_samples, "seed": args.seed,
              "score_target": configuration["sssThreshold"], "cohort_rule": configuration["cohortRule"],
              "minimum_scores": configuration["minimumSubmittedScores"],
              "rank_position": configuration["rankPosition"]}
    _progress("analysis-start", variant="primary")
    primary = analyze_transitions(prepared, **kwargs)
    sensitivities = {}
    for name, options in ((f"same_mode_{args.minimum_scores}", {"same_mode_gate": True}),
                          ("next_level_coverage", {"require_next_level_coverage": True})):
        _progress("analysis-start", variant=name)
        sensitivities[name] = analyze_transitions(prepared, **kwargs, **options)
    del prepared
    gc.collect()
    _attach_sensitivities(primary, sensitivities)
    for name, run in (("primary", primary), *sensitivities.items()):
        for cell in run["cells"]:
            cell["provenance"] = {"methodIdentity": identity, "variant": name,
                                  "catalogSha256": context["catalog"]["sha256"]}
    payload = {
        "schemaVersion": 1, "generatedAtUtc": datetime.now(timezone.utc).isoformat(),
        "methodIdentity": identity, "configuration": configuration, "provenance": context,
        "primary": _public(primary),
        "sensitivities": {name: _public(run) for name, run in sensitivities.items()},
    }
    for name, run in (("primary", primary), *sensitivities.items()):
        _atomic_gzip_lines(args.private_dir / f"{name}.private.json.gz", [run["_private"]])
    _atomic_gzip_lines(cache, [{"identity": identity, "payloadSha256": _digest(payload), "payload": payload}])
    _progress("analysis-complete", eligibleAccounts=primary["summary"]["eligibleAccounts"],
              cells=len(primary["cells"]), bootstrapSamples=args.bootstrap_samples)
    return payload


def _read_analysis(args: argparse.Namespace, identity: str) -> dict:
    with gzip.open(args.private_dir / "analysis.json.gz", "rt", encoding="utf-8") as stream:
        saved = json.load(stream)
    if saved.get("identity") != identity or saved.get("payloadSha256") != _digest(saved["payload"]):
        raise ValueError("Analysis cache is stale or damaged; run the analyze or all stage with these arguments.")
    return saved["payload"]


def _write_report(args: argparse.Namespace, payload: dict) -> None:
    _atomic_text(args.output_dir / "results.csv", render_csv(payload["primary"]["cells"]))
    _atomic_text(args.output_dir / "sensitivities.csv", render_sensitivity_csv(payload["sensitivities"]))
    _atomic_text(args.output_dir / "report.md", render_report(payload))
    _atomic_text(args.output_dir / "median-tables.md", render_median_tables(payload))
    _atomic_text(args.output_dir / "median-tables.csv", render_median_csv(payload))
    _atomic_json(args.output_dir / "results.json", payload)
    _progress("report-complete", output=str(args.output_dir), cells=len(payload["primary"]["cells"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Explicit cache-only mode; this command never fetches data.")
    parser.add_argument("--baseline", choices=("sss", "sssplus"), default="sss",
                        help="SSS (990000) or SSS+ (995000) for both cohort achievement conditions.")
    parser.add_argument("--cohort-rule", choices=("reference-next", "highest-five"),
                        help="SSS+ defaults to the highest same-mode level with at least five achievements; SSS defaults to the legacy N/N+1 rule.")
    parser.add_argument("--minimum-scores", type=int, default=100,
                        help="Minimum distinct account-wide submitted chart scores (default: 100).")
    parser.add_argument("--rank-position", type=int, choices=(5, 10), default=5,
                        help="Use the fifth-best target grade, with clear counts below five records (default: 5).")
    parser.add_argument("--phoenix2-dir", type=Path, default=ROOT / ".local-data/piu-scores/phoenix2/current")
    parser.add_argument("--catalog", type=Path, help="Phoenix 2 chart catalog. Defaults to the submitted snapshot catalog.")
    parser.add_argument("--private-dir", type=Path)
    today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--seed", type=int, default=20261022)
    parser.add_argument("--bootstrap-samples", type=int, default=2000)
    parser.add_argument("--stage", choices=("prepare", "analyze", "report", "all"), default="all")
    args = parser.parse_args(argv)
    if args.seed < 0 or args.bootstrap_samples < 0:
        parser.error("seed and bootstrap-samples must be nonnegative")
    if args.minimum_scores < 1:
        parser.error("minimum-scores must be positive")
    if args.cohort_rule is None:
        args.cohort_rule = "highest-five" if args.baseline == "sssplus" else "reference-next"
    tag = ("sssplus" if args.baseline == "sssplus" else "sss") + ("-highest5" if args.cohort_rule == "highest-five" else "")
    if args.minimum_scores != 200:
        tag += f"-{args.minimum_scores}"
    if args.rank_position != 10:
        tag += f"-rank{args.rank_position}"
    if args.private_dir is None:
        args.private_dir = ROOT / ".local-data/grade-transition-analysis" / ("current" if tag == "sss" else tag)
    if args.output_dir is None:
        prefix = "grade-transitions" if tag == "sss" else f"grade-transitions-{tag}"
        args.output_dir = ROOT / f"output/{prefix}-{today}"
    if args.catalog is None:
        args.catalog = args.phoenix2_dir / "charts.json"
    for key in ("phoenix2_dir", "catalog", "private_dir", "output_dir"):
        setattr(args, key, getattr(args, key).resolve())
    if args.output_dir == args.private_dir or args.output_dir in args.private_dir.parents:
        parser.error("private-dir must be outside output-dir so private records cannot enter aggregate exports")
    try:
        context, catalog = _input_context(args)
        prepare_identity = _prepare_identity(context)
        identity = _digest({"prepareIdentity": prepare_identity, "configuration": _configuration(args)})
        _progress("inputs-validated", submittedFileHashes=len(INPUT_FILES), catalogCharts=len(catalog), identity=identity)
        if args.stage in ("prepare", "all"):
            _prepare(args, context, catalog, prepare_identity)
        if args.stage == "prepare":
            return 0
        if not _prepared_valid(args.private_dir, prepare_identity):
            raise ValueError("Prepared evidence is missing, stale or damaged; run the prepare or all stage first.")
        if args.stage in ("analyze", "all"):
            payload = _analyze(args, context, identity)
        else:
            payload = _read_analysis(args, identity)
        if args.stage in ("report", "all"):
            _write_report(args, payload)
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Grade-transition analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
