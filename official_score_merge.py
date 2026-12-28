"""Project a validated Phoenix 2 capture into private chart rating inputs."""
from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any, Mapping

from official_scoring_sources import (
    SCORING_IDENTITY_POLICY, SCORING_SOURCE_SCHEMA_VERSION, _sha, _validate_capture,
    canonical_scoring_manifest_sha256, scoring_target_charts,
)


def official_player_key(player_id: int) -> str:
    """One stable private key per official Phoenix 2 account, independent of tags."""
    return "official-player:" + hashlib.sha256(f"source\0Phoenix2\0{player_id}".encode()).hexdigest()


def project_official_scores(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Keep the best valid score per player ID and chart, with no names in boards."""
    if (manifest.get("schemaVersion") != SCORING_SOURCE_SCHEMA_VERSION
            or manifest.get("identityPolicyVersion") != SCORING_IDENTITY_POLICY
            or set(manifest.get("_captures", {})) != {"Phoenix2"}
            or set(manifest.get("captures", {})) != {"Phoenix2"}
            or manifest.get("_manifestSha256") != canonical_scoring_manifest_sha256(manifest)):
        raise ValueError("Load a validated Phoenix2 official scoring manifest before projection.")
    capture = manifest["_captures"]["Phoenix2"]
    current = scoring_target_charts(capture["catalog"])
    if current != manifest.get("_currentCharts"):
        raise ValueError("Official scoring loaded manifest is inconsistent.")
    _validate_capture(capture, current)
    if _sha(capture) != manifest["captures"]["Phoenix2"]["sha256"]:
        raise ValueError("Official scoring capture changed after loading.")
    boards, charts, player_keys = {}, {}, {}
    for cid, chart in current.items():
        board = capture["boards"][cid]
        best = {}
        for row in board["entries"]:
            pid = row["playerId"]
            if pid not in player_keys:
                player_keys[pid] = official_player_key(pid)
            key = player_keys[pid]
            best[key] = max(best.get(key, 0), row["score"])
        if best:
            boards[cid] = dict(sorted(best.items()))
        notes = chart.get("noteCount")
        known = type(notes) is int and notes > 0
        state = {field: board[field] for field in
                 ("status", "asOf", "rawRowCount", "maxRank", "cutoffScore", "possiblyTruncated")}
        charts[cid] = {
            "mode": chart["type"], "level": chart["level"], "noteCount": notes,
            "anchorEligible": bool(best) and known,
            "comparability": ("single-source-known" if known else "single-source-unknown") if best else "no-evidence",
            "provisional": bool(best) and not known, "unknownNoteCount": not known,
            "sourceStates": {"Phoenix2": state}, "mergedPlayers": len(best),
        }
    return {
        "boards": boards, "charts": charts, "currentCatalog": capture["catalog"],
        "sourceDates": {"Phoenix2": capture["asOf"]}, "manifestSha256": manifest["_manifestSha256"],
        "diagnostics": {"observations": sum(map(len, boards.values())), "nonemptyCharts": len(boards),
                        "targetCharts": len(charts), "players": len(player_keys),
                        "boardStates": dict(Counter(b["status"] for b in capture["boards"].values()))},
    }
