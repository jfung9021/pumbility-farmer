"""Freeze cached evidence and build the isolated local Phoenix 2 event generation."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from phoenix2_event_scoring import (METHOD_VERSION, build_event_payload, canonical_bytes,
                                    resolve_event_charts, sha256, validate_event_payload)
from official_scores import validate_official_snapshot
from scripts.capture_private_score_snapshot import validate_snapshot_directory
from song_bpm_metadata import enrich_charts_bpm, validate_runtime_catalog

DEFAULT_ROOT = ROOT / ".local-data/piu-scores/phoenix2-event"
DATA = ROOT / ".local-data/piu-scores"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical_bytes(value))
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def publish_directory(staging: Path, destination: Path) -> None:
    """Allow a bounded release window for transient Windows directory watchers."""
    for attempt in range(7):
        try:
            staging.rename(destination)
            return
        except PermissionError:
            if attempt == 6:
                raise
            time.sleep(.1 * (attempt + 1))


def capture_inputs(args) -> Path:
    """Offline capture: copy hash-validated caches; perform no upstream requests."""
    manifest = validate_snapshot_directory(args.submitted, mix="phoenix2")
    eligibility, catalog, rise, official = (read(path) for path in
        (args.eligibility, args.catalog, args.rise_catalog, args.official))
    validate_official_snapshot(official)
    resolve_event_charts(eligibility, catalog, allow_provisional_preview=args.allow_provisional_preview,
                         rise_catalog=rise)
    validate_runtime_catalog(read(args.bpm_runtime))
    source_paths = {"eligibility.json": args.eligibility, "catalog.json": args.catalog,
                    "rise-catalog.json": args.rise_catalog, "official.json": args.official,
                    "bpm-runtime.json": args.bpm_runtime}
    for filename in ("snapshot_manifest.json", "charts.json", "scores.jsonl.gz", "players.json"):
        source_paths[f"submitted/{filename}"] = args.submitted / filename
    hashes = {name: file_hash(path) for name, path in source_paths.items()}
    pack_id = "inputs-" + sha256(hashes)[:24]
    destination = args.root / "input-packs" / pack_id
    input_manifest = {"schemaVersion": 2, "inputId": pack_id, "hashes": hashes,
                      "sourcePolicy": "Phoenix2-only;submitted<20;official>=20;supplemented=false",
                      "submittedAsOf": manifest["captureCompletedAtUtc"],
                      "officialAsOf": official["asOf"], "officialFetchedAtUtc": official["fetchedAtUtc"]}
    if destination.exists():
        validate_input_pack(destination)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".event-inputs-", dir=destination.parent))
        try:
            for name, path in source_paths.items():
                target = staging / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            atomic_json(staging / "input-manifest.json", input_manifest)
            validate_input_pack(staging)
            publish_directory(staging, destination)
        except BaseException:
            # Keep an incomplete staging directory private for diagnosis; never select it.
            raise
    atomic_json(args.root / "input-index.json", {"schemaVersion": 2, "inputId": pack_id})
    return destination


def validate_input_pack(path: Path) -> dict:
    manifest = read(path / "input-manifest.json")
    if manifest.get("schemaVersion") != 2:
        raise ValueError("Event input pack schema is incompatible.")
    for name, expected in manifest["hashes"].items():
        target = (path / name).resolve()
        if not target.is_relative_to(path.resolve()) or file_hash(target) != expected:
            raise ValueError("Frozen event input checksum does not match.")
    if manifest["inputId"] != "inputs-" + sha256(manifest["hashes"])[:24]:
        raise ValueError("Event input identity does not match its hashes.")
    return manifest


def load_inputs(path: Path):
    manifest = validate_input_pack(path)
    submitted_manifest = read(path / "submitted/snapshot_manifest.json")
    if submitted_manifest.get("mix") != "Phoenix2" or submitted_manifest.get("credentialStored") is not False:
        raise ValueError("Frozen submitted source is not a credential-free Phoenix2 snapshot.")
    with gzip.open(path / "submitted/scores.jsonl.gz", "rt", encoding="utf-8") as stream:
        scores = [json.loads(line) for line in stream]
    submitted = {"mix": "Phoenix2", "charts": read(path / "submitted/charts.json"),
                 "scores": scores, "captureCompletedAtUtc": submitted_manifest["captureCompletedAtUtc"]}
    runtime = read(path / "bpm-runtime.json")
    submitted["charts"] = enrich_charts_bpm(submitted["charts"], "Phoenix2", catalog=runtime)
    return (manifest, read(path / "eligibility.json"), read(path / "catalog.json"),
            read(path / "rise-catalog.json"), submitted, read(path / "official.json"))


def require_current_roster(eligibility_path: Path, pack: Path) -> None:
    """A default build must not silently ignore edits to the event's roster."""
    manifest = validate_input_pack(pack)
    if file_hash(eligibility_path) != manifest["hashes"]["eligibility.json"]:
        raise ValueError("The event eligibility manifest changed after the frozen capture. Run --stage capture with the updated roster and complete official boards, then build again; the selected generation is unchanged.")


def event_report(payload: dict, input_manifest: dict) -> dict:
    return {"schemaVersion": 2, "generationId": payload["generationId"], "localOnly": True,
            "eligibilityStatus": payload["eligibility"]["status"],
            "excludedSongCount": payload["eligibility"]["excludedSongCount"],
            "riseExcludedSongs": payload["eligibility"].get("riseExcludedSongs", []),
            "inputId": input_manifest["inputId"], "inputHashes": input_manifest["hashes"],
            "songCount": payload["eligibility"]["songCount"], "chartCount": len(payload["charts"]),
            "ratedCharts": sum(chart["estimatedDifficulty"] is not None for chart in payload["charts"]),
            "possiblyTruncatedCharts": sum(chart["possiblyTruncated"] for chart in payload["charts"]),
            "sources": payload["sources"], "blocks": payload["blocks"], "folders": payload["folders"],
            "intervals": "Not implemented in version one; no numeric confidence intervals are reported.",
            "upstreamRequests": 0}


def csv_bytes(payload: dict) -> bytes:
    stream = io.StringIO(newline="")
    fields = ["chartId", "songName", "mode", "level", "difficulty", "estimatedDifficulty",
              "difficultyDelta", "source", "sourceAsOf", "rawScoreCount", "nContributors",
              "evidenceStatus", "possiblyTruncated", "unratedReason"]
    writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(payload["charts"])
    return stream.getvalue().encode("utf-8-sig")


def build_generation(args, pack: Path) -> dict:
    input_manifest, eligibility, catalog, rise, submitted, official = load_inputs(pack)
    # Versioned fitting code and all frozen input bytes identify the immutable generation.
    code_hashes = {name: file_hash(ROOT / name) for name in
                   ("phoenix2_event_scoring.py", "official_player_scoring.py", "song_bpm_metadata.py",
                    "scripts/build_phoenix2_event_scoring.py")}
    generation_id = "event-" + sha256({"inputId": input_manifest["inputId"], "method": METHOD_VERSION,
                                        "codeHashes": code_hashes})[:24]
    destination = args.root / "generations" / generation_id
    if destination.exists():
        identity = read(destination / "build-identity.json")
        if (identity.get("method") != METHOD_VERSION or identity.get("codeHashes") != code_hashes
                or identity.get("payloadSha256") != file_hash(destination / "event.json")):
            raise ValueError("Immutable event generation build identity or checksum differs.")
        payload = read(destination / "event.json")
        validate_event_payload(payload)
        resolve_event_charts(eligibility, catalog, allow_provisional_preview=args.allow_provisional_preview,
                             rise_catalog=rise)
        if read(destination / "input-manifest.json") != input_manifest:
            raise ValueError("Immutable event generation has a different input manifest.")
        expected_csv = csv_bytes(payload)
        if (destination / "ratings.csv").read_bytes() != expected_csv:
            raise ValueError("Immutable event CSV differs from its payload.")
    else:
        payload = build_event_payload(eligibility, catalog, submitted, official,
            generation_id=generation_id, allow_provisional_preview=args.allow_provisional_preview,
            rise_catalog=rise)
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".event-generation-", dir=destination.parent))
        atomic_json(staging / "event.json", payload)
        (staging / "ratings.csv").write_bytes(csv_bytes(payload))
        atomic_json(staging / "report.json", event_report(payload, input_manifest))
        atomic_json(staging / "input-manifest.json", input_manifest)
        atomic_json(staging / "build-identity.json", {"method": METHOD_VERSION, "codeHashes": code_hashes,
                                                     "payloadSha256": file_hash(staging / "event.json")})
        publish_directory(staging, destination)
    # The selector changes only after a complete immutable generation exists.
    atomic_json(args.root / "index.json", {"schemaVersion": 2, "generationId": generation_id,
                                           "payloadSha256": file_hash(destination / "event.json")})
    return event_report(payload, input_manifest)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--stage", choices=("capture", "build", "report"), default="build")
    result.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    result.add_argument("--input-pack", type=Path)
    result.add_argument("--allow-provisional-preview", action="store_true")
    result.add_argument("--eligibility", type=Path, default=ROOT / "config/phoenix2-event-songs.json")
    result.add_argument("--catalog", type=Path, default=DATA / "phoenix2/charts.json")
    result.add_argument("--rise-catalog", type=Path, default=DATA / "phoenix2-event/rise.json")
    result.add_argument("--official", type=Path, default=DATA / "official/phoenix2/current.json")
    result.add_argument("--submitted", type=Path, default=ROOT / ".local-data/piu-scores/phoenix2/current")
    result.add_argument("--bpm-runtime", type=Path, default=ROOT / "config/phoenix2-song-bpm-runtime.json")
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    if args.stage == "capture":
        pack = capture_inputs(args)
        print(json.dumps({"stage": "capture", "inputId": pack.name, "upstreamRequests": 0}))
        return 0
    if args.stage == "report":
        index = read(args.root / "index.json")
        generation_id = index.get("generationId", "")
        import re
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,100}", generation_id):
            raise ValueError("Selected event generation ID is invalid.")
        destination = args.root / "generations" / generation_id
        if file_hash(destination / "event.json") != index["payloadSha256"]:
            raise ValueError("Selected event payload checksum differs.")
        payload = read(destination / "event.json")
        validate_event_payload(payload)
        report = event_report(payload, read(destination / "input-manifest.json"))
    else:
        if args.input_pack:
            pack = args.input_pack
        elif (args.root / "input-index.json").exists():
            pack_id = read(args.root / "input-index.json")["inputId"]
            import re
            if not re.fullmatch(r"inputs-[0-9a-f]{24}", pack_id):
                raise ValueError("Frozen event input selector is invalid.")
            pack = args.root / "input-packs" / pack_id
        else:
            pack = capture_inputs(args)
        if not args.input_pack:
            require_current_roster(args.eligibility, pack)
        report = build_generation(args, pack)
    print(json.dumps({"stage": args.stage, "generationId": report["generationId"],
                      "songCount": report["songCount"], "charts": report["chartCount"],
                      "ratedCharts": report["ratedCharts"], "eligibilityStatus": report["eligibilityStatus"],
                      "upstreamRequests": 0}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, FileNotFoundError) as error:
        print(f"Event build stopped: {error}", file=sys.stderr)
        raise SystemExit(2)
