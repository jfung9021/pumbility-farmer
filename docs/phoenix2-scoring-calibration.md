# Phoenix 2 scoring calibration

## Recommendation

Keep both score models. Use submitted player histories as a cross-check when a new chart reaches unusually many players, then narrow only final Scoring distributions with fewer than 70% of rated charts in their official level. Keep Clearing, Co-op, actual scores and the maximum Pumbility rule intact.

## Evidence and limits

The December 28 release has 449 debuts and 2,401 inherited Singles and Doubles charts. The debut definition matches the site's filter, including newly added charts for older songs. At levels 20–24, 93% of debut leaderboards versus 57% of inherited leaderboards were potentially truncated. The median D20 debut had 126 distinct submitted players versus 26 for inherited charts. A full top-300 board cannot distinguish these participation levels. A chart that attracts more competitors can have a stronger top 300 even at the same underlying difficulty.

Each player contributes one successful best per chart. There are no attempt logs. Unique participation captures reach, not how often an individual practiced. New songs may really be easier, and selection, player mix, practice and chart style can all contribute. An across-the-board bonus would make some genuinely easy charts too hard.

Compare each submitted player against their own older charts in the same mode and level. This controls for much of the skill mix and provides an uncapped check against the official board. Never join identities across sources. Compare relative positions against older charts rather than converting raw points directly to level fractions. General uses score differences and SSS+ uses the difference in attaining 995,000. Below 20, SSS+ already uses submitted target data and the comparison showed no consistent underestimation. Leave its participation correction off.

## Comparison on the December 28 release

Run `python scripts/analyze_debut_calibration.py <pre-change-compact.json> <phoenix2-current.json>` on the matching private capture. Four deterministic player partitions swap estimation and evaluation halves, giving eight comparisons. Each half estimates a chart's position against older charts using the same players' differences. The score is mean absolute error in percentile points against the other half's position. Lower is better. The flat alternative adds 0.25 to every evaluated debut.

| Debuts | Charts | Original | Flat | Matched only | Matched with participation |
|---|---:|---:|---:|---:|---:|
| General 16–19 | 180 | 13.56 | 12.59 | 8.94 | 9.34 |
| General 20+ | 228 | 17.89 | 14.85 | 12.22 | 13.42 |
| SSS+ 16–19 | 180 | 19.69 | 28.45 | 20.11 | 20.11 |
| SSS+ 20+ | 228 | 20.38 | 18.99 | 17.43 | 17.84 |
| General 20+, easiest fifth in the evaluation half | 98 | 7.15 | 11.14 | 6.93 | 6.77 |
| SSS+ 20+, easiest fifth in the evaluation half | 123 | 8.77 | 12.34 | 9.22 | 8.67 |

The matched-only variant had lower overall error. Participation limits the upward adjustment for charts with ordinary reach and produced slightly smaller errors for the easiest fifth at 20+. The difference on that subset is small. Favor this conservative option to avoid raising genuinely easy charts, and keep SSS+ 16–19 unchanged before compression.

The 408 distinct evaluated debuts had enough support in both halves in at least one split. A chart can land in the easiest fifth in some splits only. The original published model and participation counts stay fixed. Only the matched outcomes are split, and the published model can already reflect some of those players. These overlapping comparisons check agreement with another sample of best scores. They do not estimate first-play difficulty, prove a practice effect, or constitute a prospective test.

## Implementation plan

1. Pin the same private submitted boards used by the current pipeline. Identify debuts using the launch catalog. Compute chart aggregates only, with no new fetches. Test the proposed rule against unchanged ratings and a flat +0.25 using separate halves of the submitted players.
2. Require at least four other inherited charts per player in the folder. Exclude the chart itself. Limit each General difference to ±40,000 points. Require at least ten matched contributors for a debut and twenty rated inherited reference charts with at least five matches each. Skip uninformative comparisons.
3. For an above-median-reach debut, find the difficulty at its matched performance percentile among inherited charts. Move halfway toward it only when the check indicates a harder chart, capped at +0.50 levels before recentering and compression. Ramp the adjustment from zero at the inherited median reach to full weight at three times the median, with reduced weight below twenty matched players. Use the adjustment for General and for official SSS+ only.
4. Recenter each mode, level and scoring goal separately. Count using the site's truncated tenths. If below 70%, scale midpoint distances uniformly until the nearest ceil(0.70 × rated charts) fit. Keep whole ties. Keep narrower distributions unchanged. Carry the same fixed mapping through interval endpoints. Recompute scoring ranks and maximum Pumbility from full precision. Store reversible inputs privately and display each chart's adjustment in its evidence.
5. Replay the captured production release, verify exact recovery and unchanged Clearing, test public projections and build the app. Push and merge the production branch, deploy the merged revision, run the cached-input tier publication and check the public list, detail dialogs and per-folder results.

The new scale can change the size of intervals. They are conditional on fixed comparison and spread adjustments and exclude uncertainty in those adjustments. The 70% target is a display convention, not evidence that 70% of charts are correctly graded.

## Full release replay

The December 28 production checkpoint replay adjusted 313 General and 163 SSS+ debut estimates before centering. Of 49 mode, level and goal groups with ratings, 25 required compression and 24 kept their width. All reached at least 70%. The earlier checkpoint was recovered exactly. Clearing and Co-op stayed unchanged.

| Within official level | Before | After |
|---|---:|---:|
| General, levels 20–23 | 456 / 1,130 | 795 / 1,130 |
| SSS+, levels 20–23 | 559 / 1,130 | 797 / 1,130 |
| General, all levels | 1,900 / 2,844 | 2,281 / 2,844 |
| SSS+, all levels | 1,222 / 2,578 | 1,873 / 2,578 |
