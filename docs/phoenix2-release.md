# Phoenix 2 release record

The 28 December 2026 pull began at 00:55:08 UTC and completed at 01:27:01 UTC. Its private run ID is `20261228T005508Z-050a7535404d`. No earlier export, prepared cohort, player cache or model supplied an input. The app fetched 10,868 requests in this run. A separate player refresh read seven additional upstream pages after the build.

| Source or result | Verified count |
| --- | ---: |
| Phoenix 2 charts | 5,030 |
| Consenting accounts | 1,125 |
| Submitted best scores | 165,842 |
| Unsupplemented scoring boards | 1,456 |
| Ranked histories | 7,000 |
| Players with 200 official charts | 592 |
| Raw Single and Double charts | 2,850 |
| Measured charts | 2,816 |
| Single, Double and Co-op tier rows in the workspace | 2,995 |
| Verified recommendation object descriptors | 116 |
| Hosted input shards and separate local result shards | 113 each |
| Pro profiles ready | 495 |
| Pro suggestions | 33,545 |
| Grade transition cells | 80 |

## Decisions

- Both builds read the same capture. Keep the newer production goal set and eligibility rules. Leave the workspace’s local score experiments on their existing branch.
- A version of a song that debuted in an earlier game can be played today. The release displays debut metadata from the current catalog. No score or rating comes from the debut version.
- The current RISE catalog excludes 12 of the provisional event variants, covering 94 chart IDs. The unchanged source roster therefore yields 68 songs and 498 chart IDs, with 496 rated. Confirmed inclusions still require an evidence URL.
- An existing lower-tail exception and the next D20 chart changed order when the width model compared the exception with the other chart’s pre-adjustment value. Use the saved published values and interval endpoints for the crossing blocks. Preserve ties and resume using unadjusted inputs once order agrees. Both validators check the same rule.
- Run the analyzer and the registration replay with `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1`. This avoids differences in floating-point reductions. Publication checks exact hashes.
- The active workspace aggregate exceeded its 12 MB budget. Keep the ordinary interval endpoints and move redundant per-variant interval deltas to the existing lazy chart details. The resulting workspace API response is 11,226,125 bytes. The full chart records remain intact.

## Database procedure

Use the schema owner’s original migration in an isolated local PostgreSQL database, then run `scripts/rehearse_phoenix2_retirement.py` with the disposable loopback URL. The rehearsal checks an empty installation, a populated upgrade, a mixed model attached to a current run, rollback, active-job rejection, changed hashes and missing verification. The [schema owner](https://github.com/Jonathan-Fung-Gaming/bite-open-card-draw/tree/main/supabase) maintains the migration, seed assertions and rollback guard. A fresh build omits the 64 mutable score profile shards from the upload. Retire the old copies with the other obsolete artifacts. Tests using sibling table names were exercised with stand-in relations on loopback.

Use the production branch’s `scripts/release_phoenix2.py` functions from an authenticated operator session. Retain the original inventory of keys, sizes, hashes, storage paths and row revisions outside source control. Build the release manifest only after verifying the API and private checkpoint. Rehearse activation and retirement on loopback before staging immutable files. Verify every uploaded binary by readback. Stage the new versioned keys on the unaliased build. Refuse an unknown key, an outstanding job, a newer consent withdrawal or a changed input. Hold the publication lock across the canonical import and the pointer transaction.

After smoke and rollback verification, use the pinned retirement checksum in the same transaction as the [forward migration](../migrations/20261228010000_phoenix2_only.sql). Empty databases need no release receipt. Populated databases require both verification receipts plus exact keep and retirement lists. Only delete private storage paths after the metadata transaction commits and the paths have no surviving database references. Preserve unrelated diagnostic artifacts and the BPM revision token.
