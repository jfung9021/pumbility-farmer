"""Validate BPM metadata and optionally publish a fresh Pro bundle."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_REFERENCE_ROOT = PROJECT_ROOT / "runtime_reference_data"


def main() -> int:
    sys.path.insert(0, str(PROJECT_ROOT))
    from scripts.build_song_bpm_runtime import build, render
    compiled = render(build(PROJECT_ROOT / "config"))
    if (PROJECT_ROOT / "config/phoenix2-song-bpm-runtime.json").read_text(encoding="utf-8") != compiled:
        raise RuntimeError("BPM runtime metadata is stale. Run npm run bpm:build before deployment.")
    counts = {}
    if os.getenv("PRO_RECOMMENDATIONS_PUBLISH_ON_BUILD") == "1":
        from scripts.publish_pro_pumbility import publish_bundle
        counts["proRecommendations"] = publish_bundle(RUNTIME_REFERENCE_ROOT / "pro-recommendations-bootstrap.json.gz")
    print(json.dumps({"status": "staged", **counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
