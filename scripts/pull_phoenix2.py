"""Pull a complete, isolated set of current inputs. Never advance a live pointer."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from piu_misgrade_analyzer import PiuScoresClient, ApiError
from scripts.capture_private_score_snapshot import capture_private_snapshot, _ensure_git_ignored
from scripts.capture_pro_pumbility import capture, utc_now, write_json, same_instant
from official_scoring_sources import normalize_scoring_board, scoring_target_charts, _state


class FreshClient(PiuScoresClient):
    """Keep the rich catalog for official boards. Never store raw account profiles."""
    def __init__(self, destination, **kwargs):
        super().__init__(**kwargs)
        self.destination = destination
        self.histories = set()

    def fetch_page_collection(self, initial_path, params=None):
        params = dict(params or {})
        if initial_path != "api/v2/players" and params.get("mix") != "Phoenix2":
            raise ValueError("Unexpected game version in fresh capture")
        if "recordedAfter" in params or "minLevel" in params:
            raise ValueError("A full capture cannot use partial history")
        rows = super().fetch_page_collection(initial_path, {**params, "limit": 500})
        if initial_path != "api/v2/players" and any(r.get("mix", "Phoenix2") != "Phoenix2" for r in rows):
            raise ValueError("Conflicting game version in upstream result")
        if initial_path.endswith("/scores"):
            self.histories.add(initial_path)
        elif initial_path in ("api/v2/charts", "api/v2/songs"):
            path = self.destination / (initial_path.split("/")[-1] + ".json")
            if not path.exists():
                write_json(path, rows)
        return rows


def pull_boards(client, catalog, path):
    targets = scoring_target_charts(catalog)
    if not targets:
        raise ValueError("No official scoring targets")

    def fetch(cid):
        try:
            raw = client._get_json(f"api/v2/official/charts/{cid}/board",
                                   params={"mix": "Phoenix2", "supplemented": "false"})
        except ApiError as exc:
            if "HTTP 404" not in str(exc) or "No official board is mirrored" not in str(exc):
                raise
            return _state(cid, "Phoenix2", "not-mirrored", utc_now())
        if raw.get("mix", "Phoenix2") != "Phoenix2":
            raise ValueError("Official board mix changed")
        return normalize_scoring_board(cid, "Phoenix2", raw, utc_now())

    boards = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for board in pool.map(fetch, targets):
            boards[board["chartId"]] = board
            if len(boards) % 100 == 0:
                print(f"Official scoring boards {len(boards)}/{len(targets)}", flush=True)
    dates = {b["asOf"] for b in boards.values() if b["asOf"]}
    if len(dates) != 1 or set(boards) != set(targets):
        raise ValueError("Incomplete official capture or source date changed")
    write_json(path, boards)
    return dates.pop(), len(boards)


def pull():
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]
    run = ROOT / ".local-data" / "phoenix2-rebuild" / run_id
    _ensure_git_ignored(run / "capture.json")
    run.mkdir(mode=0o700, parents=True, exist_ok=False)
    print("Fresh private run", run_id, flush=True)
    started = utc_now()
    client = FreshClient(run, api_key=os.environ["PIU_SCORES_API_KEY"])
    data = run / "piu-scores"
    submitted = capture_private_snapshot(client, data / "phoenix2", restart=True)
    if len(client.histories) != submitted["players"]:
        raise ValueError("A submitted score history was skipped")
    catalog = json.loads((run / "charts.json").read_bytes())
    date, count = pull_boards(client, catalog, run / "boards.json")
    pro, profiles = capture(client, data / "pro-modes/current", restart=True)
    if not same_instant(pro["snapshotAt"], date) or len(pro["officialProfiles"]) != len(pro["rankings"]["data"]):
        raise ValueError("Official rankings and boards do not cover one complete generation")
    # RISE membership is used solely to exclude songs from the local event.
    rise = PiuScoresClient.fetch_page_collection(client, "api/v2/charts", {"mix": "Rise", "limit": 500})
    if not rise or any(row.get("mix") != "Rise" for row in rise):
        raise ValueError("Missing event exclusion catalog")
    write_json(run / "rise.json", rise)
    receipt = {"runId": run_id, "mix": "Phoenix2", "startedAtUtc": started, "completedAtUtc": utc_now(),
               "players": submitted["players"], "scores": submitted["scoreRows"], "charts": len(catalog),
               "officialBoards": count, "asOf": date, "rankedPlayers": len(pro["officialProfiles"]),
               "readableProfiles": len(profiles), "requests": client.request_count}
    receipt["files"] = {p.relative_to(run).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in run.rglob("*") if p.is_file()}
    write_json(run / "capture.json", receipt)
    print(json.dumps({k: v for k, v in receipt.items() if k != "files"}))


if __name__ == "__main__":
    pull()
