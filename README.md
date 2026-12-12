# Pumbility Farmer

The [Phoenix event scoring archive](archive/phoenix-event-2026/README.md) preserves
the one-time local tier list and its frozen aggregate results for future reuse.
It installs no live route and is excluded from deployment uploads.

Pumbility Farmer is a PIU Phoenix difficulty analyzer and Vercel web UI with Scoring, Clearing, and Pumbility tier lists. Its scoring list combines normalized Phoenix 1 and Phoenix 2 score evidence against the current Phoenix 2 catalog. Phoenix 1 is a frozen, privacy-safe source captured on August 7, 2026; Phoenix 2 remains live and uses the upstream `mix=Phoenix2` filter. Singles and Doubles rankings are completely independent. Co-op has its own combined 2x-5x scoring analysis because those charts have no official difficulty rating. Published Singles and Doubles analysis starts at level 16, while player baselines and contribution cutoffs use each eligible player's complete mode history, including levels below 16.


## General Pumbility recommendations

General uses only submitted Phoenix 2 PIUScores results for player skill, peer
selection, targets, and gain baselines. Singles and Doubles independently sum
their highest 50 chart Pumbility contributions, including charts below level 16.
A mode requires 50 known unique nonbroken results. Valid zero-Pumbility results
remain known observations; missing results never become empty Top 50 slots.

For a mode total P, select every other account in [P,P+200]. If fewer than
20 peers qualify, backfill to 20 with the nearest lower totals, breaking
ties by stable PIUScores account ID. Each chart uses peers with both a valid raw
score and a recorded plate on that chart. The target uses the score median and
the lower ordinal median of their actual plates, ordered RG, FG, TG, MG, SG, EG,
UG, PG. Missing plates do not receive a substitute target observation. The score
target is the earned grade's lower boundary, except PG requires 1,000,000.
Sparse paired coverage is labeled.

Recommendations cover current S16+/D16+ charts with positive expected Top 50
gain, including charts without a fitted tier estimate. There is no converted
scoring-skill window or estimated-difficulty ceiling. Overall preserves each
mode's targets and recomputes gains against the combined Singles+Doubles Top 50.
Every viable list combines two competition ranks with equal weight: projected
gain descending and the number of eligible peer results meeting or exceeding
the target score descending. The smallest rank sum sorts first, before the
50-row display limit; difficulty filters preserve that order. General requires
neither an official account nor an official rank. Co-op retains its separate
goals and rating method, using other accounts' Phoenix 2 chart results for the
target-score support count and the same combined-rank ordering.

Refresh and test locally without rebuilding existing tier analyses:

```powershell
.venv/Scripts/python.exe scripts/capture_private_score_snapshot.py --mix phoenix2
.venv/Scripts/python.exe scripts/build_local_recommendations.py --recommendations-only
$env:PIU_LOCAL_ANALYSIS = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

The capture reads `PIU_SCORES_API_KEY` from the environment. Private inputs stay
under `.local-data/piu-scores/phoenix2/current`; generated shards and the peer
model remain under `.local-data/piu-scores/recommendations`. Existing tier
estimates are display annotations with their own source policy. The peer model
is Phoenix 2 only and uses no Phoenix 1 fallback or official score reconstruction.

To rebuild the production recommendation model from already published inputs,
use the password-protected `POST /api/jonathan/refresh?mode=recommendations`.
It reuses stored snapshots and current tier annotations, binds the model to the
existing published analysis run, and advances only the recommendation pointer.
See the [recommendations-only operator runbook](docs/recommendations-only-refresh.md)
for admission, cancellation, and verification steps.

## Pro Farming recommendations

Open `/recommendations?view=pro&mode=overall` for Phoenix 2 recommendations for
the official overall Pumbility top 500. Pro has Overall, Singles and Doubles
tabs. Singles uses its own mode Top 50 and recommends S23+; Doubles independently
uses its own mode Top 50 and recommends D24+. Each mode tries peers up to +100,
+150, then +200 mode Pumbility; when still below ten peers, it fills with the
nearest lower-mode-Pumbility players. Each chart uses the observed official peer
scores' linearly interpolated 50th percentile (median), truncated to its earned grade.
The raw percentile determines the
assumed plate: MG through 995,000, SG above 995,000, and PG at exactly 1,000,000.
Actual Phoenix 2 PIUScores results take precedence when they match or improve
the captured official score; missing results are filled from official placements
using the same MG/SG/PG guesses. A known better actual chart value is preserved.
Each mode has an inspectable Top 50 and source labels; at least 50 usable charts
are required. A mode total is not compared with the official combined total.
Missing observations are never treated as empty Top 50 slots.

Overall combines the finalized Singles/Doubles targets, then calculates expected
overall gains against the player's reconstructed combined Top 50. Its baseline
merges both modes' known chart values, keeps the strongest 50 and exposes the
50th cutoff. An existing Top 50 chart replaces its own contribution; other charts
replace the cutoff. Overall removes zero-gain targets and ranks the remaining
pool by the sum of overall-gain rank and target-score support rank. Singles and
Doubles use the same equal-weight ranking against their own mode gains. Support
counts selected peers' chart scores at or above the recommendation's target.
Targets, peer evidence and original mode gains are retained. Singles and Doubles
still show their own mode Top 50 gains. Reconstructed values can differ from the
game's official overall total, especially when plates are estimated. If one mode
is unavailable, the other remains usable.

Capture fresh real data and start the local UI:

```powershell
npm run pro:refresh
$env:PIU_LOCAL_ANALYSIS = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

The capture uses the existing `PIU_SCORES_API_KEY` configuration. Official boards,
rankings and personal scores are fetched from Phoenix 2 only. It matches readable
PIUScores profiles to the official ranking by exact full game tag, fetches fresh
personal scores where available, and captures all 1,000 ranked players' published
score histories across the current chart catalog to construct the peer population.
Only official overall top-500 recipients are eligible. Pro Farming offers players
with a usable personal or reconstructed baseline for testing. If neither source
provides a usable Top 50, it explains that the cutoff is unavailable.

Private inputs and generated local artifacts live in
`.local-data/piu-scores/pro-modes/current`. `npm run pro:build` rebuilds targets from
those inputs without another upstream fetch. A refresh resumes matching weekly
board and official player captures but always rereads the mapped players' personal scores. Immutable
player generations are written before the public index changes. Source dates,
adaptive cohort details and per-chart score coverage remain visible; ten cohort
members do not guarantee ten recorded scores on each chart. Production API
readers use the private `analysis/pro-recommendations/modes/current` artifact prefix;
these local commands do not deploy or publish production data.

Production releases can supply an ignored, private
`runtime_reference_data/pro-recommendations-bootstrap.json.gz` bundle and set
`PRO_RECOMMENDATIONS_PUBLISH_ON_BUILD=1` for that deployment. The backend build
validates one generation, stages its profiles, reads them back, then advances the
private Pro index. The bundle is excluded from Git and included only in the
private service upload. Builds without the explicit flag do not publish Pro data.
The Recommendations page remembers the last selected view in this browser; an
explicit `view` URL parameter takes precedence.


## Official leaderboard player comparison

Open `/official-leaderboard-comparison` to compare two official players' BPM
profiles and scores on every current S20+/D20+ chart. Both players remain side by
side on phones. The chart-type and difficulty controls filter the score list;
the radars always summarize all eligible 20+ records. Missing scores display
`--`, including charts with no score for either player.
Both player lists require at least 200 distinct recorded official chart scores,
counting Singles and Doubles together across the comparison's 20+ scope.

Build comparison artifacts from the existing private official Scoring manifest
and cached Phoenix 2 chart/BPM metadata, without fetching upstream data:

```powershell
npm run analyze:official-comparison
$env:PIU_LOCAL_ANALYSIS = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

The radar estimates Pumbility from each official score's Phoenix 2 grade and
current official level, assuming **SG below 1,000,000 and PG at exactly
1,000,000**. Each mode/BPM bucket uses its five highest estimates, padding sparse
buckets with zeros. The exact contributing charts, scores, assumed plates, and
Pumbility values are included in the profile so the selected BPM comparison can
show how each player's estimate was calculated. Ties are ordered by song name
then chart ID. Empty buckets remain unknown. Source dates and recorded
coverage are visible. Variable-tempo songs use their selected focal BPM; unknown
focal values exclude a chart only from the radar. The builder publishes an index last, after immutable per-player
generation files. Rerun it when the official captures or BPM metadata change.

Local artifacts live under `.local-data/piu-scores/official/comparison/current`.
Hosted readers use the equivalent private Blob prefix
`analysis/official-comparison/current`; generating local files does not publish
them or deploy the feature.

## Display BPM and focal BPM

Current Phoenix 2 chart labels retain the complete corrected `bpmMin`–`bpmMax`
interval, including decimal precision. Tier artwork shows it in the bottom left
of every square. Numerical filters use inclusive `bpmFocal` membership. Personal
Skill Radar and official comparison categories use the same focal value with
half-open categories (`<150`, `[150,160)`, …, `[210,220)`, `220+`). For example,
Transmission displays `100–225` and filters as `169`; The Devil displays
`130–240` and categorizes as `240`; Appassionata displays `160–210` and uses `210`.
Moment Day displays and uses `158`.

The four accepted source/override files in `config/phoenix2-song-*.json` compile
into `config/phoenix2-song-bpm-runtime.json`. Runtime readers do not require the
dated research outputs. Exact song names and song variants are preserved, and
Phoenix 1 archive evidence is unchanged. New unmatched ranges stay visible with
unknown focal BPM until a decision is recorded. No request-time upper-bound
guess is made.

```powershell
npm run bpm:build
npm run bpm:check
.venv/Scripts/python.exe scripts/build_bpm_metadata_view.py --source PATH_TO_EXISTING_TIERS --output SEPARATE_STAGED_PATH --public
.venv/Scripts/python.exe scripts/build_local_skill_radar.py --bpm-policy focal-v1 --tiers SEPARATE_STAGED_PATH
.venv/Scripts/python.exe scripts/build_official_player_comparison.py --bpm-policy focal-v1
```

`bpmPolicy=focal-v1` explicitly selects the new API contract. Metadata views pin
`bpmMetadataVersion=1` and a deterministic `bpmMetadataRevision`, separately from
the numerical tier generation. The personal radar uses method 8/profile 13 and
official comparison schema 3. Legacy selectors retain their existing contracts.
The builders stage complete generations and select them only after writing all
profiles. They reuse cached scores and tier fits without a score fetch or refit.
Python metadata views verify and re-sign a published public tier payload; local
TypeScript projections retain the original publication as base evidence and do
not claim its signature applies to the derived view.

For stored chart metadata, `scripts/backfill_song_bpm_metadata.py` provides a
separate pinned dry-run/apply migration and optional local snapshot staging.
Follow `--help`; apply requires the saved plan, rechecks active chart IDs and
revision hashes, and updates only chart metadata under the publication lock.
Do not use the full snapshot importer for this metadata-only change. Players,
consents and score history are preserved. Local artifact generation does not
publish artifacts, run this database migration, or deploy production.

The correction inventory, provenance and accepted focal values are recorded in
`output/bpm-semantics-plan-2026-10-24/metadata-baseline.json`; implementation and
verification results are in `output/bpm-implementation-2026-10-24/`.

## Analysis method

### Source-aware scoring goals

The tier selector offers **General** and **SSS+** (995,000, selected by default).
The SSS+ threshold is inclusive. Standalone SSS difficulty is excluded from public
choices and chart variants; historical SSS calculations remain available internally
where the SSS+ calculation needs them. Actual SSS game grades remain intact.
Pumbility uses the higher selected Scoring and Clearing difficulty, followed by
the recorded folder adjustment described below. SSS+ combines Phoenix 1 and Phoenix 2
official best scores for 20+ charts; lower charts use submitted records. The target
model, boundary/rare-success estimates, median calibration, smooth tail policy,
and final folder width follow the approved local methodology. D26+ Clearing uses
combined official clearer histories, including D24/D25, treating Phoenix 1 caps as
informational. Other Clearing and player/recommendation methods retain their
existing definitions.

`config/chart-source-exclusions.json` excludes changed chart/version performance
before merging, qualification, and fitting. Mopemope D26 initially excludes Phoenix
1. Raw captures remain available. The recorded midpoint adjustment applies once (75% retained for new generations; 50% for historical generations);
final width preserves folder medians, order, ties, and the global extreme budget.

Hosted publication enables `PIU_SOURCE_AWARE_TIERS=1` alongside the existing
hybrid, average, official-Scoring, submitted-Clearing, and midpoint flags. Daily
refreshes use the same methodology. Private fits are addressed by observed-board,
source-board, target, bootstrap, seed, and model-code identities; each missing
cohort is checkpointed in a separate worker invocation. Completed bootstrap
batches can resume only under the identical cohort, selected regularization,
full-fit alignment, seed, and numerical recipe; the 200 refits are unchanged.
The approved schema-162 release retains General and SSS+ and adds official
S24/D25 clearer histories, provisional estimates from observed capped boards,
and a uniform 0.75 width multiplier for all Singles/Doubles difficulty tiers. Every folder is centered
at official level + 0.5, separately for Scoring and Clearing. Pumbility uses the
higher full-precision component and then its own folder-median shift. Version 2
applies half of a negative offset and the full positive offset: downward-adjusted
medians sit halfway between their raw median and official level + 0.5. Version 1
artifacts retain their original full offsets. Missing
components remain Unrated. Each additive transition is privately checkpointed;
raw fits, evidence status, and earlier immutable schemas remain available.
This release uses the combined frozen Phoenix 1 and current Phoenix 2 evidence.
Only the tier publication needs rebuilding when these rating rules change;
recommendation models and personal score synchronization are independent.

The protected tier-only rebuild (`POST /api/jonathan/refresh?mode=tiers`)
queues a durable publication job without fetching scores or fitting recommendations.
Inspect `GET /api/jonathan/tier-publication?jobId=...` until the job completes.
Protected `/api/jonathan/tier-fits` controls inspect
input hashes and accept completed fits only when current source identities and
the converged 200-bootstrap policy match.

Normal refreshes build missing SS/SS+ artifacts from their pinned observations
before publication. Each continuation prepares one cohort, fits one cohort, or
assembles one goal artifact. Verified matching artifacts skip this work; changed
source inputs cannot attach stale goals.

For a cache-only SS/SS+ backfill, use authenticated
`POST /api/jonathan/refresh?mode=scoring-goal-backfill`, then inspect the same
tier-publication status endpoint. This job uses the existing queue, global lease,
and immutable captured inputs. Completion reports `cached` and `promoted: false`:
it saves both goals without changing live ranking pointers. Run one normal
stored-input reanalysis (`mode=reanalyze`) after completion to publish the matching
goals, recommendation index, and chart details atomically. Changed sources reject
stale goal attachments. The recurring eight-fit legacy loop stays unchanged;
missing SS/SS+ goals complete in bounded continuations before publication.
Each goal has its own source/mode calibration, refinement, centering,
and bounded-tail policy; historical General, SSS, SSS+, and Clearing values remain
unchanged on identical inputs.

Numerical cache fingerprints separate solver/runtime dependencies and the selected
target policy from publication/storage formatting. Compatible legacy artifacts
are adopted only after their producer recipe and input identities are verified.
Preparation is pinned before the first fit; later publication phases use verified
small receipts instead of repeatedly downloading full snapshots. Private artifact
writes use bounded batches, with publication markers written last.

The public schema-57 presentation (schema 58 with matching extra goals) retains active ratings and explanations while
omitting historical rollback copies. A full validated, compressed audit artifact,
previous public baseline, and publication hashes remain private. The local builder
continues to emit the complete reversible generation with
`npm run analyze:source-aware`.

### Submitted cross-level Clearing

The local Clearing candidate combines submitted successful PIUScores records from
both Phoenix versions, deduplicated by account and current chart ID. It requires
100 valid distinct same-mode clears, including history below the display floor.
Clearing-tier skill averages the player's 30 hardest unique clears by current
official level. Personal ratings and recommendation calculations keep their
existing definitions.

Tier cards and chart details show the limited-data warning when the displayed
rating uses fewer than ten valid records. Clearing counts qualified clearers;
Scoring counts the observations used by its selected model. Pumbility warns when
either component has fewer than ten. Boundary Scoring counts all usable board
records, including records below the target.

Each chart uses the linearly interpolated tenth percentile of qualified clearers'
skills. Comparable charts with at least 20 qualified clearers can set reference
medians; five charts establish a folder anchor at level + 0.5. One piecewise-linear
curve per mode maps every chart across levels 16+, with provisional boundary tails
and unsupported folders. These successful best records do not identify a pass
probability; missing records remain unknown. Clearing intervals are not estimated.

```powershell
.venv/Scripts/python.exe scripts/build_local_recommendations.py --cross-level-clearing
```

This atomically updates the local combined tier artifact, preserving Scoring,
Co-op and recommendation files, and saves chart comparisons under
`output/cross-level-clearing-2026-10-17/` (override with `--clearing-audit-dir`).
Open `/tier-list?mode=singles&metric=clearing`. The Only 20+ filter remains available;
Clearing itself also covers the existing level-16+ chart population.

Schema 43 retains the previous Scoring schema identity and adds a distinct Clearing
policy and source/catalog hashes. Readers still accept legacy schemas. Hosted
analysis enables this path only with `PIU_CROSS_LEVEL_CLEARING=1`, independently of
the official Scoring/Clearing flags; no local rebuild changes hosted settings.
New checkpoint policies reject old method generations. The full specification is
in `docs/cross-level-clearing-implementation-plan.md`.

### Official cross-level Scoring S20+ / D20+

The opt-in cross-level model uses official-only Phoenix 1 and Phoenix 2 boards,
matching unambiguous full game tags and retaining the **maximum raw score** for
each player/chart. Current Phoenix 2 chart IDs, modes and levels define scope.
Singles and Doubles each have one connected shared-player comparison model across
all levels 20+. Charts below 20 do not enter its fit or calibration and their
Scoring and derived tier-list Pumbility are Unrated. Clearing, Co-op and player
skill/recommendation calculations keep their existing methods.

Each supported folder's median reference-chart score cost maps to level + 0.5.
Reference charts require ten contributing players and comparable note counts; five
reference charts establish an anchor. Each mode needs at least three anchors,
including level 20. Exponential segments connect those empirical anchors; tangent
linear tails are explicitly provisional extrapolations. The curve is monotone,
but empirical anchors do not force every successive level gap to grow. Conditional
bootstrap intervals hold the fitted chart effects and anchors fixed and do not
include missing-attempt, identity, model-fit or calibration uncertainty.

Prepare private identity-retaining sources, then overlay the existing local tier
artifact (which supplies unchanged Clearing values):

```powershell
.venv/Scripts/python.exe scripts/capture_official_scoring_sources.py
.venv/Scripts/python.exe scripts/build_local_recommendations.py --cross-level-scoring
$env:PIU_LOCAL_ANALYSIS = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

A complete research capture can be imported offline instead of fetching again:

```powershell
.venv/Scripts/python.exe scripts/capture_official_scoring_sources.py --import-research .local-data/analysis/official-cross-level-2026-10-17
```

The private manifest defaults to `.local-data/piu-scores/official/scoring/manifest.json`;
content-addressed per-mix captures retain their separate source dates and raw tags.
Those captures must never be copied to public output. Changed or unknown note-count
comparability keeps the raw maxima but marks estimates provisional and excludes
them from reference anchors. Renamed players cannot be reliably joined by this API.

Open `/tier-list?mode=singles&metric=scoring` or the Doubles equivalent and select
**Only 20+**, immediately after **All**, to filter by current official level. This
filter also works with Clearing and Pumbility; Co-op retains its player-count filters.

Schema 42 is read alongside legacy schema 41 for rollback compatibility. Hosted
writers remain on their existing method unless `PIU_OFFICIAL_CROSS_LEVEL_SCORING=1`
is explicitly enabled. That flag requires the private Scoring manifest and its
referenced captures under `analysis/private/official/scoring/`; it is independent
of the existing Phoenix 2 Clearing source flag. All source/catalog hashes and
method identities invalidate incompatible checkpoints. No local build enables
the hosted flag or publishes a generation.

### Official Scoring S23+ / D25+ and Clearing S25+ / D26+

Capture the mirrored Phoenix 2 boards and rebuild only the tier aggregate:

```powershell
.venv/Scripts/python.exe scripts/capture_official_score_snapshot.py
.venv/Scripts/python.exe scripts/build_local_recommendations.py --official-tiers
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Open `http://127.0.0.1:3000/tier-list?mode=singles&metric=clearing` and select S25
or higher (D26 or higher in Doubles). The capture uses the existing
`PIU_SCORES_API_KEY` credential and always requests `supplemented=false`.
Private inputs live in `.local-data/piu-scores/official/phoenix2/current.json`;
the public aggregate contains no player identities. Capture resumes an interrupted
snapshot only when its boards belong to the same upstream weekly snapshot.

Schema 41 (official method version 15) uses official Scoring for S23+/D25+ and
official Clearing for S25+/D26+. Below those respective cutoffs, each metric retains
its original player-submitted method. Pumbility takes the maximum of the selected Scoring and Clearing difficulties, requiring both components.
Scoring compares each player's best scores within the same mode and official level.
Players normally need three other charts. Smaller folders use all available
comparisons; a folder without a normal panel can fall back to one other chart.
These comparisons are provisional. No comparable history means Unrated (including
single-chart folders). There is no top-30% or submitted-score fallback.

For player p and chart c, let d[j] be the fitted chart effect in score points:

`gap[p,c] = mean(score[p,j] + d[j] for other observed charts j) - score[p,c]`.

Solve `d[c] = mean(gap[p,c])` jointly over shared-player comparison graphs, using
pair weights `1 / (player chart count - 1)`. Each player's total weight for a
target chart is one. Anchor each connected component's median effect at zero.
Disconnected groups are provisional and cannot be compared reliably across groups.
This adjusts for observed chart selection, not unknown effort or missing attempts.

`personalDifficulty[p,c] = officialLevel + 0.5 + folderScale * gap[p,c] / 10000`.

The chart difficulty is exactly the equal-player mean of personal values before
display truncation. Every player in a mode/level uses the same **linear** coefficient.
Use at least eight charts with ten eligible players and normal connected comparisons
as the reference set. Let `spread = Q90(abs(rawDelta))` for that set:

`folderScale = min(1, 0.45 / spread)` (1 when spread is zero).

This shrinks a broad central distribution without stretching a narrow one. There
are no endpoint clamps, minimum/maximum-chart constraints, or maximum level shift.
Tails may cross official levels even without an outlier label. Sparse folders use
the nearest supported same-mode coefficient (lower level wins distance ties),
or 0.4 when no supported donor exists.

Scoring outlier labels require ten eligible players, normal connected comparisons,
and a gap beyond two IQRs outside the supported chart quartiles (IQR floor 2,000
points). These labels are diagnostic only and never change numeric estimates.
Diagnostics include eligible players, mean score gap, disagreement, comparison
group size and provisional status. The 95% intervals use 1,000 deterministic
shared-player bootstrap samples with fitted adjustments and scales held fixed;
they exclude model-fit uncertainty, effort, selection and truncation bias.
At least five contributing players are required for an interval.
Private per-player diagnostics can be generated with
`python scripts/diagnose_official_player_scoring.py`; public output has no identities.

Clearing uses the **20th percentile of
clearer ability**, with linear interpolation and equal weight per eligible player.
For each player, ability is the average official level + 0.5 of their 25 hardest
other distinct clears. At least 25 other clears are required, and the chart being
rated is always excluded. Only official S22+ histories inform Singles and D23+
histories inform Doubles. History boards below each metric's cutoff support player ability without changing that metric's submitted-score ratings. Clearing through S24/D25
uses the original submitted-score 10th-percentile method, including its 50-clear
player eligibility rule. The 300-score Clearing default applies only at S25+/D26+.


The folder reference is the median ability percentile among uncapped charts with
usable histories in that same official mode/level. Let `n` be eligible clearers
and `N` be all observed unique clearers:

`weight = n / (n + 20) * n / N`

`rawDelta = 0.70 * weight * (chartAbilityPercentile - folderReference)`.

Clearing uses `folderScale = 0.45 / Q90(abs(rawDelta))` with no multiplier cap,
using at least five uncapped reference charts having ten eligible clearers each.
This expands or compresses the reference spread so roughly 90% of those charts
fall within level + 0.05 to level + 0.95 (the displayed x.0–x.9 buckets), separately
for each official level. It is not an exact 90% guarantee across every chart.
Both signs share one coefficient and tails are unbounded. Sparse folders borrow
the nearest supported same-mode scale; with no donor or zero reference spread,
the coefficient is 1. Capped and unrated charts never set the reference.

A Clearing outlier label still requires a supported folder, at least twenty
eligible clearers, 50% history coverage, and both the raw delta and its full
conditional interval beyond the same three-IQR fence (IQR floor 0.07). It no longer
determines whether a chart can cross levels. A crossing is displayed separately
from statistical-outlier and limited-evidence labels.

`Clearing = level + 0.5 + calibratedDelta`.

Leaderboard size affects evidence strength, not the raw difficulty signal. Small
samples or incomplete histories pull toward the folder midpoint; no eligible
clearers means Unrated. Missing histories are never interpreted as failed clears.
At least five eligible players are needed for the displayed 95% bootstrap interval
of the ability percentile (1,000 deterministic resamples). Histories, folder references and coefficients stay fixed. Difficulty intervals use
the same linear transform and exclude preference bias and calibration uncertainty.
Displayed player skills and recommendations retain their existing definitions.

A board with at least 300 raw rows or a rank reaching 300 is excluded from the
Clearing folder reference. Its Clearing estimate defaults to the **lowest uncapped nonempty
Clearing estimate in its own mode/level folder**, after calibration, rather than
x.0. If no such chart exists, the folder midpoint x.5 is an explicitly labeled
fallback. Its Scoring estimate uses observed players with comparable histories. Its visible appearances
still support player histories, but its own lower-tail ability does not set the
Clearing estimate. Cap defaults are labeled provisional or insufficient evidence.

To add missing tier and history boards to an existing same-week snapshot without replacing its boards:

```powershell
.venv/Scripts/python.exe scripts/capture_official_score_snapshot.py --extend-existing
```

The capture includes S23+/D25+ Scoring boards, S25+/D26+ Clearing, and S22+/D23+ Clearing history by default. Broader cached snapshots remain valid when they contain all required boards and only known catalog charts; extra boards outside the required scope are ignored. Extension refuses a different upstream
week and leaves the current snapshot untouched; a normal fresh capture is then needed.

Estimates can cross official levels. Pumbility takes the component maximum,
calculated before rounding. Lower-level estimates and Co-op stay unchanged;
overall rank positions can move. Official calibration never consumes submitted
scores, and missing official evidence has no submitted-score fallback.

The shared production builder also accepts an explicit `official_snapshot` input.
Hosted workers opt in with `PIU_OFFICIAL_HIGH_LEVEL_TIERS=1` and require a staged
private artifact at `analysis/private/official/phoenix2.json`. Missing inputs fail
the build, and changed snapshot hashes invalidate resumed tier checkpoints.
This local workflow neither stages that hosted artifact nor enables or deploys
the hosted change. The local Supabase model builder accepts `--official-snapshot`.
Run `--tiers-only` to regenerate the previous submitted-source tier aggregate.

### Scoring tiers with level-specific spreads

Run `.venv/Scripts/python.exe scripts/build_local_recommendations.py --tiers-only`
to rebuild only local tiers from cached Phoenix snapshots. Production refreshes
use the same model. Each chart uses its linearly interpolated 50th-, 75th-, and 90th-percentile
scores, with one equally weighted successful best-score record per player/chart.
Phoenix 2 has overlap precedence; Phoenix 1 retains note-count normalization.
No skill baselines, player-history minimums, Pumbility filters, or top/recent windows
select or adjust these observations.

The three-score profile is matched against a continuous, smoothed reference curve
independently for Singles and Doubles. Matching uses weighted mean squared score
differences with weights `1, 1, 2`: the 90th percentile has double weight.
The 10th and 25th score percentiles are excluded from both the chart profiles and their reference curves.
This raw match is then centered in its own
official mode/level folder:

```text
proposal = official level + 0.5
         + scale[mode, level] * (raw profile match - median raw profile match in that folder)
```

Each rated folder median is level + 0.5. Scales are selected separately by mode and
level on the 0.00-1.00 hundredth grid. Supported narrow folders have a soft target
of 1.00 grade across the central 80% of chart matches; broader baseline spreads
are retained as larger targets. Neighbor smoothing stabilizes sparse folders.
A joint dynamic program balances spread, smoothing, and a soft penalty of 0.05
per two-grade move beyond ten across both modes. Three to ten is a diagnostic
range: there is no forced minimum and no hard upper limit. A two-grade move is
proposal >= official level + 2 or < official level - 1 after export, including
limited-data charts. See [the implementation plan](docs/scoring-profile-level-scales-plan.md)
and [experiment specification](docs/local-scoring-percentile-experiment.md).

The tier model recalculates Scoring ranks/bands and Pumbility while preserving the
independent Clearing and Co-op methods. Production tiers use schema 26. Pumbility
uses the unrounded maximum of scoring and clearing, requiring both components. Recommendation
projections and player scoring skill keep their existing scoring model.
`--scoring-profile` (alias `--scoring-percentile`) runs the same tier calculation
with the schema-25 local diagnostic marker. These local tier commands do not fetch
upstream data or rebuild recommendations. In production, the protected
`/api/jonathan/refresh?mode=reanalyze` route rebuilds tiers and the current
recommendation/clearing-skill artifacts from stored snapshots without fetching scores.

### Regular scoring and recommendation model

Each mode is processed separately:

1. Deduplicate to a player's best score per chart.
2. Exclude broken, non-finite, zero, and negative Pumbility rows, then rank the
   remaining scores within Singles or Doubles.
3. Require at least 50 positive-Pumbility scores in that mode for Phoenix 2.
   The frozen Phoenix 1 source retains its historical 30-score minimum.
4. Use the mean of ranks 11–30 as the player's mode-specific skill baseline.
5. Select both the top 20% of that player's valid scores by Pumbility and the
   most recent 20% by `recordedAt` within the mode. The two windows use the same
   rounded-up per-player limit and are deduplicated by player/chart before chart
   analysis. If their union contains fewer than 100 scores, use the player's top
   100 by Pumbility instead (or all available scores when the player has fewer
   than 100).
6. Calculate a signed residual between each retained chart and the player's baseline.
7. Within each mode, compare a chart only with measured charts at the exact same official level; the median chart residual is that folder's reference.
8. Estimate Pumbility per level independently for Singles and Doubles by comparing
   scores from the same player in narrow raw-score bands. Calibration never uses
   chart residuals and never silently falls back to the former `50` divisor. Its
   positive empirical scale is version-specific, which supports the larger
   Phoenix 1 Pumbility scale without applying Phoenix 2 bounds.
9. Estimate mode-wide empirical-Bayes shrinkage from within-chart noise and
   between-chart variance.
10. Anchor the typical official level `L` chart at `L + 0.5` and shrink
    low-evidence estimates toward that reference.

The displayed difference uses 40% of the calibrated residual conversion to keep
the estimated scoring-difficulty range from becoming overly wide:

```text
difficulty difference = -0.4 × shrunk Pumbility residual / Pumbility per level
estimated scoring difficulty = official level + 0.5 + difficulty difference
```

Before Phoenix 1 evidence enters a cross-version analysis or recommendation
model, matching Phoenix 1 and Phoenix 2 chart catalogs are compared by stable
chart ID. When both catalogs provide positive but different note counts for the
same chart and mode, the Phoenix 1 score is normalized to the Phoenix 2 note
denominator:

```text
normalized score = 1,000,000
                   - (1,000,000 - Phoenix 1 score)
                   × Phoenix 1 note count / Phoenix 2 note count
```

This catalog-derived rule exactly reproduces the former hand-authored
corrections for `Solve My Hurt - SHORT CUT - D26` and `Slam D24`, and applies
the same treatment automatically to every comparable chart. Missing, invalid,
unchanged, or cross-mode note-count pairs are left unchanged. Phoenix 2 scores
are never converted. Each normalized score also selects the corresponding
Phoenix 1 Pumbility band for combined tier evidence.

The combined Phoenix 1 and Phoenix 2 Singles/Doubles estimator also weights each
observation by how closely the player's source-specific ranks 11–30 skill rating
matches the chart's official-level midpoint. For official level `L`, the
midpoint is `L + 0.5` and the smooth ability weight is:

```text
distance = abs(player skill rating - (official level + 0.5))
ability weight = 1 / (1 + distance²)
observation weight = Phoenix source weight × ability weight
```

The weight is `1.0` at the midpoint, `0.5` one level away, `0.2` two levels
away, and remains positive while approaching zero for increasingly distant
players. Phoenix 1 and Phoenix 2 both use source weight `1` in the tier lists.
Adjacent-folder What-if estimates recalculate the same curve against the
hypothetical folder midpoint.

A negative value is easier to score than the typical chart in the same mode and official level. Continuous estimates are not hard-clamped to the official folder, but the `L + 0.5` center and evidence shrinkage mean that an estimate below `L` requires an unusually strong within-folder signal.

The scoring tier list fits legacy and new Phoenix 2 charts together within each mode.
Both Phoenix sources retain their existing normalization, overlap precedence, and equal
weights. Scoring baselines, eligibility, calibration, shrinkage, ranks, and What-if
references use complete mode histories and official folders. This is the same combined
scoring estimator used by recommendations; there is no extra final-median adjustment.

The combined Singles/Doubles estimator does not apply the legacy large-folder
range compression on top of nearby-ability weighting. Its folder range scale is
always `1.0`; standalone Phoenix analyses retain their existing compression.

The tier-list What-if selector stores and displays only the adjacent official folders, one level
below and one level above the chart, with level 16 as the minimum. These are chart-only projections;
they do not rerank or regroup the tier list.

The analyzer does not use the chart catalog's existing `scoringLevel` or an existing tier list.

### Clearing and Pumbility tier difficulty

The Clearing list uses every available unique player with a nonbroken record for a chart
in either Phoenix source. Each chart counts once per player across sources and repeated
plays. Valid zero-Pumbility clears and charts below level 16 count toward player history.

**Clearing skill** requires at least 50 unique current-catalog clears in the relevant
mode. Sort those charts by their current official Phoenix 2 level, hardest first, and
average the entire top 50: exactly 50 charts. Ties use chart ID without expanding the
window. Singles and Doubles qualify separately; there is no Overall clearing skill.
Players with fewer than 50 clears remain in clear counts but not the skill sample.

**Scoring skill** retains the existing recommendation calculation: the top 20 Phoenix 2
Pumbility scores when available, otherwise 20 normalized Phoenix 1 scores, otherwise the
available Phoenix 2 scores, converted to the mode-specific equivalent level. Clearing
skill does not change scoring eligibility or recommendation rankings and projections.

For each chart, calculate the single 10th-percentile clearing skill using linear
interpolation across all eligible clearers' ratings. This is a percentile value, not
an average of a percentile range. If no eligible ratings are available, the chart is
Unrated. Center those percentile values within each exact mode/official-level folder:

```text
clearing difficulty = official level + 0.5
                      + 0.70 * (chart's 10th-percentile clearing skill
                                - median chart 10th-percentile clearing skill in the folder)
pumbility difficulty = max(scoring difficulty, clearing difficulty)
```

The fixed Clearing spread multiplier is `0.70`. On the cached September 26, 2026
population, 15 charts across Singles and Doubles have proposals two or more official
grades away: `estimate >= level + 2` or `estimate < level - 1`. This widens Clearing
deviations by about 7.7% from the previous `0.65` setting. Future data
can change the count; the scale is fixed rather than automatically fitted each run.

Calibration always uses the chart's official-level folder, even when an estimate
crosses a level boundary. For example, a D23 estimated at 22.9 remains 22.9 and uses
the D23 reference. The median estimate for S20 is 20.5 before display truncation.
Estimates are not clamped to an official level
or to the level-16 display minimum. Pumbility uses unrounded component estimates and
is Unrated if either component is missing. It is not recentered.

Clearing evidence is Published with at least 10 rated clearers, Provisional with
5–9, Insufficient with 1–4, and Unrated without an estimate. The existing limited-data
warning remains separate: it appears below 20 rated clearers, or when either
component has limited support in Pumbility. Details display each component's support.
These lists describe the observed successful-player population, not pass probability.

Select the metric on `/tier-list`, or link directly using
`/tier-list?metric=clearing&mode=singles` or `metric=pumbility`. The two new metrics support
Singles and Doubles; Co-op remains available under Scoring. Official labels and filters
retain the chart's official level. Confidence intervals and What-if remain Scoring-only.
Normal aggregate refresh regenerates all three lists together from the private snapshots.

In Tier Bands, charts within each band sort by the active metric's signed difference:
`estimated difficulty - (official level + 0.5)`, ascending. For example, an S20 estimated
at 21.5 has a difference of +1.0. Compact and detailed layouts use the same full-precision
order, with song name and chart ID breaking ties. Estimated Difficulty groups continue
to sort by the estimated difficulty itself.

### Co-op tier difficulty

Co-op difficulty is estimated independently from the Singles and Doubles residual models. The current
Phoenix 2 2x, 3x, 4x, and 5x charts share one catalog and one tier list. Phoenix 1 and Phoenix 2
observations are merged per player and chart with Phoenix 2 precedence. Before charts are compared,
miss points are adjusted for a source-specific player-strength percentile and Phoenix source using
all observations. Tier ordering then uses the conditional 75th-percentile score for a median-strength
Phoenix 2 player. That conditional quantile provides the outlier robustness; raw chart scores and
residuals are not trimmed.

The robust chart ordering is calibrated monotonically through continuous anchors at 10, 16, and
24.9. Published difficulties truncate those values to whole-number buckets from 10 through 24, so
the median measured chart is anchored at 16 while the hardest chart can retain a 24.9 internal
rating. This is a calibration of observed chart order, not a percentile quota: it does not force a
normal distribution, and any number of charts may share an integer difficulty.

Co-op recommendation base goals are assigned from that whole-number tier difficulty rather than
from a chart's population score. Harder difficulties receive progressively lower letter-grade
goals. A player's note-count-normalized Phoenix 1 personal best is truncated to the lower score
boundary of its achieved Phoenix 2 grade and supersedes the base goal when it is higher. Every goal
uses a Fair Game plate, and one base-goal contribution from every current chart clears the 16,000
Co-op Rating `[CO-OP] Master` threshold with extra leeway. The raw per-chart q75 result remains
analysis provenance and is not used as the recommendation target.

## Magnitude bands and relative ranks

The primary scoring tiers use seven fixed absolute bands. Overrated and
Underrated begin beyond `±0.50`; the inner boundaries are `±0.30` and `±0.10`.

The bands are not filled by quota: a folder may contain several charts in a band
or none when its measured charts genuinely have similar scoring difficulty.

Larger folders naturally have more chances to contain a tail value, so the
centered differences for every chart in a folder are multiplied by
`min(1, expectedNormalMax(30) / expectedNormalMax(n))`, where `n` is the number
of measured charts in that folder. This normalizes the expected range to a
30-chart reference. The correction grows slowly with the expected extreme
(roughly with the square root of the log of chart count), never expands a
folder, and never assigns categories by quota. A genuinely strong point
estimate can therefore remain Overrated or Underrated regardless of its
publication status or confidence interval.

| Difficulty difference | Effect band |
| ---: | --- |
| `< −0.50` | Overrated |
| `−0.50 to −0.30` | Very Easy |
| `−0.30 to −0.10` | Easy |
| `−0.10 to +0.10` | Medium |
| `+0.10 to +0.30` | Hard |
| `+0.30 to +0.50` | Very Hard |
| `> +0.50` | Underrated |

Midpoint-percentile deciles remain available as a separate within-folder rank.
Their labels are deliberately descriptive rather than semantic:

| Within-level percentile | Group |
| ---: | --- |
| `0–10%` | Easiest 10% |
| `10–20%` | 10–20% percentile |
| `20–30%` | 20–30% percentile |
| `30–40%` | 30–40% percentile |
| `40–50%` | 40–50% percentile |
| `50–60%` | 50–60% percentile |
| `60–70%` | 60–70% percentile |
| `70–80%` | 70–80% percentile |
| `80–90%` | 80–90% percentile |
| `90–100%` | Hardest 10% |

The percentile and numerical effect answer different questions: percentile shows
placement in the folder, while the effect band preserves magnitude in level units.

## Python CLI

Install Python 3.12 dependencies:

```bash
python -m pip install -r requirements.txt
```

Run the controlled validation fixture:

```bash
python piu_misgrade_analyzer.py synthetic --output-dir ./synthetic_demo
```

Analyze a cached snapshot:

```bash
python piu_misgrade_analyzer.py cache \
  --mix phoenix2 \
  --raw-dir ./piu_phoenix_run/raw \
  --output-dir ./piu_analysis
```

Run against PIU Scores using a server-side environment variable:

```bash
export PIU_SCORES_API_KEY='piu_scores_live_...'
python piu_misgrade_analyzer.py live --output-dir ./piu_analysis
```

Primary outputs include:

- `web_results.json`: complete UI data contract with separate `singles` and `doubles` arrays.
- `singles_rankings.csv` and `doubles_rankings.csv`: independent mode rankings.
- `chart_tiers.csv`: combined export with an explicit mode column.
- `analysis_summary.json`: method and coverage diagnostics.
- `player_baselines_pseudonymous.csv`: separate player-mode baselines with hashed IDs.
- `folders/*.csv`: one export for every level-16+ folder found in the catalog.

## Private local snapshot and visual analysis

Local methodology work can use privacy-minimized snapshots of Phoenix 2 best scores visible to
the configured credential. A community-tool key can read only players who explicitly
shared data with that tool; this is not a global PIU Scores export.

The local snapshots live under `.local-data/piu-scores/<mix>/`. Raw player IDs and score histories are
never served to the browser. Phoenix 2 snapshots retain the consented username required by the
recommendation dropdown, while game tags and all other profile fields remain excluded. In local
mode, the dashboard reads each mix's chart-level aggregate
from `analysis/web_results.json`, including the re-analyzed Phoenix 1 result. A legacy Phoenix 2 aggregate at
`.local-data/piu-scores/analysis/web_results.json` remains readable until it is replaced.

Set the credential in the current PowerShell process and capture a complete snapshot:

```powershell
$env:PIU_SCORES_API_KEY = "piu_scores_live_..."
npm run snapshot:local
Remove-Item Env:PIU_SCORES_API_KEY
```

`snapshot:local` remains a Phoenix 2 alias. Phoenix 1 stays archived in the application, but an
explicit one-time replacement capture is available with `npm run snapshot:phoenix1:rebuild`.
That command discards the old local checkpoint and captures Phoenix 1 from scratch; it is not a
recurring refresh path.

The capture follows every API cursor, uses the shared rate limiter and retry behavior, strips
profile fields, validates references and uniqueness, and promotes staged files only after the
snapshot passes validation. An interrupted capture can resume from its private staging file; use
`python scripts/capture_private_score_snapshot.py --restart` to discard that checkpoint.

Analyze the cached data without network access and launch the existing dashboard:

```powershell
npm run analyze:local
npm run dev:local
```

`npm run analyze:local` re-analyzes the cached Phoenix 1 and Phoenix 2 snapshots and builds the
private local recommendation index. Use
`npm run analyze:phoenix1` or `npm run analyze:phoenix2` to re-analyze only one version.
The Phoenix 1 result is written only to `.local-data`; the frozen public archive is not changed.

The recommendation build also writes minimized tier-list score overlays to
`.local-data/piu-scores/recommendations/tier-scores.json`. To generate only those
overlays from the cached Phoenix 2 snapshot and existing tier list, without
rerunning numeric analysis, run
`.venv/Scripts/python.exe scripts/build_local_recommendations.py --tier-scores-only`.
The overlay uses each retained actual Phoenix 2 score and its same-record plate,
including charts outside the Top 50; it does not use projected or Phoenix 1 scores.

To test the local tier lists using Phoenix 2 data only, run
`.venv/Scripts/python.exe scripts/build_local_recommendations.py --phoenix2-only`.
This uses the cached Phoenix 2 snapshot, excludes Phoenix 1 from tier model inputs
and clearing history, and marks the tier page as a local experiment.
Recommendations and both raw snapshots stay unchanged. Run the same command
without `--phoenix2-only` to rebuild the usual combined results.

To rebuild just the normal combined tier lists from both
cached sources, run `.venv/Scripts/python.exe scripts/build_local_recommendations.py --tiers-only`.
This preserves the recommendation index and generations and does not pull fresh data.
Run without `--tiers-only` to regenerate personal clearing ratings as well.

To refresh only the existing tier artifact's producer identity and derived
Pumbility fields, run
`.venv/Scripts/python.exe scripts/build_local_recommendations.py --refresh-tier-metadata`.
This keeps Scoring, Clearing, Co-op, recommendations, and personal-score artifacts
intact and records the inherited base generation as provenance. It does not refit
models or read score snapshots. New generations use the component maximum;
supported historical average generations retain their original values and labels
when read. Production-format maximum generations are also accepted without
rewriting their metadata. See the [parity implementation plan](docs/production-local-tier-parity-implementation-plan.md).

To retain 75% of the initial Scoring and Clearing distances from each chart's official
level + 0.5, run
`.venv/Scripts/python.exe scripts/build_local_recommendations.py --compress-tiers`.
Schema 44 retains the original fitted values and difficulty intervals in
`initialFit`, applies the version-2 factor 0.75 after calibration (version 1 retains 0.50), and derives Pumbility
from the higher adjusted component. Repeated conversions and metadata refreshes
reuse the original fit, so compression does not compound. Scoring/Clearing overlay
commands preserve this policy on an already processed aggregate. Hosted builders
can opt in with `PIU_TIER_MIDPOINT_COMPRESSION=1`; legacy generations remain readable.
See the [compression plan](docs/midpoint-compression-implementation-plan.md).
See the [75% width implementation plan](docs/tier-width-75-percent-implementation-plan.md) for the current factor and historical compatibility.

Open `http://localhost:3000`. Local mode is enabled by the ignored `.env.local` file. The dashboard
shows a **Local snapshot** badge and its refresh button reloads the aggregate from disk instead of
starting a production job. After changing the methodology, run `npm run analyze:local` again and
click **Reload local results**; another API pull is needed only when fresher score data is desired.

For a fast deterministic iteration, call the cache command directly with `--bootstrap-samples 0`.
Use the production bootstrap setting before accepting a methodology change. Chart jacket URLs are
not cached, so images still require network access even though the ranking analysis does not.

The leading dot and Git ignore protect against accidental discovery and commits, not unauthorized
local access or disk theft. On Windows, `attrib +H .local-data` can additionally hide the directory
in Explorer, but it is not a security control. Delete `.local-data/piu-scores` to remove all locally
captured private data.

## Web application

Install frontend dependencies and build:

```bash
npm install
npm run typecheck
npm run build
```

The frontend is a Next.js application. `/` is the feature landing page, `/tier-list` contains the
combined Phoenix rankings dashboard, and `/recommendations` contains the player-specific route.
The unlinked, `noindex` `/jonathan` page contains the password-protected operator refresh controls.
Phoenix 1 loads the frozen public artifact at `/data/phoenix1.json`;
`/api/analyze?mix=phoenix1` redirects to that canonical copy.
Phoenix 2 remains the default. The Python function at `/api/analyze` supports:

- `GET /api/analyze?mix=phoenix2`: load the latest successful `AnalysisPayload`.
- `GET /api/analyze?mix=phoenix2&jobId=...`: load a matching 24-hour queue-job status.
- `POST /api/analyze?mix=phoenix2`: protected administrator trigger; requires `X-Analysis-Run-Secret` matching `CRON_SECRET` and queues or follows a Phoenix 2 refresh. Add `fullSync=true` to discard the incremental watermark and refetch every consented player's complete score history.
- `POST /api/jonathan/refresh?mode=incremental|full|reanalyze|recommendations|official`: protected operator trigger; requires `X-Jonathan-Password` matching `JONATHAN_PASSWORD`. Incremental refresh ignores the freshness cooldown but retains the score watermark; full refresh discards it. Reanalysis rebuilds results from the stored production snapshots without fetching upstream scores or replacing the snapshots. `recommendations` rebuilds only recommendation models and input shards from published snapshots and current tier annotations, retaining the published tier analysis run. With cross-level Scoring enabled, `official` captures current official leaderboards in private storage and advances the complete manifest only after validation. Run it before an incremental refresh or reanalysis to use fresh official evidence; it does not publish tiers itself.
- `POST /api/jonathan/cancel?jobId=...`: uses the same operator password to request cancellation of an analysis job. Cancellation acceptance does not prove a running invocation has drained; follow the [recommendations-only runbook](docs/recommendations-only-refresh.md) before starting replacement work.
- `POST /api/jonathan/refresh?mode=official-status`: uses the same operator password and returns only source dates and fetch timestamps from the last complete official manifest. This read-only check can confirm completion after a long capture connection disconnects.

Official capture runs in bounded batches and returns `official-sources-progress`
with aggregate board counts while incomplete. Repeat `mode=official` until it
returns `official-sources-refreshed`. Partial captures stay private; the complete
manifest advances atomically only after both sources validate.
- `POST /api/deploy?mix=phoenix2`: validate and acknowledge a legacy signed deployment event without starting analysis.
- `GET /api/recommendations/players`: return consented usernames and mode eligibility without raw IDs; successful lists are cached for five minutes with stale revalidation.
- `GET /api/recommendations?playerKey=...&mode=overall|singles|doubles|coop`: return only the requested mode from the last cached recommendation for one player. Omitting `mode` retains the full compatibility response. The default Overall response includes canonical `difficultyOptions` but omits its large filter pool; add `difficulty=S16` (for example) to return only that exact Overall difficulty slice.
- `POST /api/recommendations/refresh?playerKey=...&mode=...`: synchronize only that player's new Phoenix 2 scores and queue a lightweight recommendation calculation; requests for the same player within 60 seconds are deduplicated. A fresh response honors the optional mode and Overall difficulty projection used by the GET endpoint.
- `GET /api/recommendations/refresh?jobId=...`: poll a player-refresh job.
- `GET /api/tier-list`: return the public combined Phoenix 1 and Phoenix 2 tier aggregate.
- `GET /api/tier-list/scores?playerKey=...&mode=singles|doubles|coop`: return the selected player's retained Phoenix 2 score and plate code for charts in the current tier mode. The response contains only the public player key, mode, sync timestamp, and `{chartId, score, plateCode}` rows, with `Cache-Control: no-store`. Internal player IDs and raw score histories remain server-side.

Phoenix 1 POST, cron, deployment, worker, and publisher paths reject updates as archived.

The Phoenix 1 chart cards also show official-rating changes in Phoenix 2. A separate
annotation file maps chart IDs to their Phoenix 1 and Phoenix 2 ratings, so these labels do not
modify the frozen scoring analysis. The current import contains 231 level-16+ changes from the
`Phoenix 2 build` worksheet: 197 uprates and 34 downrates. Regenerate the annotation layer from
an updated copy of the source workbook with:

```powershell
python scripts/import_phoenix2_rerates.py "C:\path\to\PIU Phoenix 2 chart rerates & removals.xlsx"
```

The importer pairs multi-chart rows, resolves documented title aliases, matches the frozen archive
by song and Phoenix 1 difficulty, and fails instead of publishing partial or ambiguous matches.

The response contracts are:

```text
200 { outcome: "fresh", generatedAtUtc, nextAllowedAtUtc }
202 { outcome: "started" | "existing", job }
409 { outcome: "busy", activeMix, error }
409 { outcome: "archived", archiveUrl, error }
```

The `fresh` response shape remains compatible for when the cooldown is restored, but it is not emitted while the successful-run freshness window is zero.

The browser polls active jobs every two seconds (ten seconds in a hidden tab), displays the synchronization stage and player progress, then reloads the latest rankings after completion. All responses are read as text before conditional JSON parsing so a platform-generated timeout page is shown as a useful message instead of a JSON syntax error.

The FastAPI publisher and Celery subscriber declared in `pyproject.toml` run as a private-data backend in Vercel Services; the Next.js UI remains the frontend service. The subscriber uses Vercel Queues through the `vercel://` broker. PostgreSQL stores durable jobs, snapshots, analysis and recommendation JSON, while private Supabase Storage holds binary model artifacts. The logical artifact keys include:

Population analysis is resumed through fresh-process continuations: `analysis`, `combined`,
`model-prepare`, `model-fit-singles`, `model-fit-doubles`, `model-assemble-overall`, `model`,
`snapshot`, database registration, and atomic publication. Singles and Doubles are fitted
independently; Overall is assembled from those two outputs and is never fitted as a third model.
Every continuation validates immutable generation and input digests before reusing committed work.

- `analysis/phoenix2/latest.json` — current Phoenix 2 aggregate.
- `analysis/combined/latest.json` — current combined tier-list aggregate.
- `analysis/private/phoenix2-current.json` — private, privacy-minimized incremental snapshot.
- `analysis/private/phoenix1.json` — frozen private Phoenix 1 recommendation and plate evidence.
- `analysis/recommendations/latest.json` — compact player index and atomic pointer to the current daily model generation.
- `analysis/recommendations/indexes/<generation>.json` — immutable rollback pointer for a published or shadow generation.
- `analysis/recommendations/models/<generation>.json` — daily catalog, plate-population, recommendation-method, and score-model metadata.
- `analysis/recommendations/models/<generation>.npz` — compressed, non-pickle population score surfaces and chart-indexed all-score peer cohorts.
- `analysis/private/recommendation-inputs/<generation>/{phoenix1,phoenix2}/*.json` — private ten-player input shards used by player-only refreshes.
- `analysis/private/recommendation-player-state/<playerKey>.json` — newest incrementally merged Phoenix 2 state for one player.
- `analysis/recommendations/players/<playerKey>.json` — cached public-safe top-50 result and bounded mode-specific chart pools for one player; Overall stores ordered references to the canonical Singles and Doubles rows rather than duplicate chart objects. Each bounded Top 50 row includes its exact display score, while private IDs and complete raw score histories are not stored.
- `analysis/phoenix2/staging/<job>.json` — resumable 50-player checkpoints.
- `analysis/phoenix2/runs/*.json` — the latest ten immutable Phoenix 2 aggregate runs.

The old `analysis/latest.json` key is retained only as a historical compatibility key and is no longer written. The live runtime has no Vercel Blob or Runtime Cache persistence path.

Seed the frozen Phoenix 1 recommendation evidence once, from the verified local archive, before
the first production recommendation refresh:

```powershell
npm run seed:phoenix1
```

The recommendation engine treats Phoenix 2 `charts.json` as a strict allowlist. Charts absent
from that catalog are removed completely. For the same player and chart, a Phoenix 2 score always
supersedes Phoenix 1; Phoenix 1 is used only when no Phoenix 2 score exists. Version-specific
Pumbility residuals are converted to level units before evidence is combined.

Player rating history is selected independently for Singles and Doubles. The public recommendation
rating averages ranks 1-20 by Pumbility and converts that average to the continuous chart level where
an S with Fair Game earns the same Phoenix 2 Pumbility. A mode uses Phoenix 2 once it has 20 valid,
deduplicated scores; below that threshold it uses a complete Phoenix 1 top 20, then any available
Phoenix 2 history. This public rating is displayed on the page and sets the recommendation ceiling at
one estimated-difficulty point above the rating for that mode.

Score projections use a separate rating calculated with the same S-and-Fair-Game conversion from
Pumbility ranks 11-30. Phoenix 2 supplies that window at 30 valid scores; otherwise a complete
Phoenix 1 ranks 11-30 window is used. A mode without either complete 30-score source still receives
top-50-based farm-edge recommendations, but it does not receive personal projected scores. When
training or projecting an already-played target chart, that chart is removed from the projection
window and rank 31 is promoted when available. Played status, existing Pumbility, current top-50
totals, and projected gain always use Phoenix 2.

The recommendation page opens on **Overall**, followed by **Single**, **Double**, and **Co-op**. Overall keeps
the mode-specific rating and projection for every chart, merges the displayed top 50 from each
eligible mode, recalculates each candidate's gain against one shared Single-and-Double Phoenix 2
pool, and displays the best 50 merged opportunities. Overall Pumbility is the sum of the highest 50
Phoenix 2 Pumbility values in the union of the player's Single and Double scores; it is not the sum
of both mode totals. If only one mode can be rated, Overall still uses that mode's recommendations
and explains which source is unavailable, while every existing Phoenix 2 score in either mode still
participates in the Overall total.

The current top-50 total also drives the progress indicator. Single and Double use their separate
Phoenix 2 skill-title ladders (Beginner, Intermediate, Advanced, Expert, and the mode-specific
Single Master title at 19,000 and Double Master title at 19,500). Overall uses the Phoenix 2 Pumbility rank ladder from Unranked through the five
divisions of Bronze, Silver, Gold, Platinum, Diamond, Red Beryl, and Alexandrite, followed by
Phoenix at 20,000. Phoenix 1 may supply an existing rating or projection fallback, but never a
current Pumbility total or progress value.

Co-op is eligible for every named Phoenix 2 player and has no 30-score readiness gate. Current Co-op
Rating sums the contribution from every unique Phoenix 2 Co-op chart PB rather than retaining a top
50. Its title ladder runs from no title through `[CO-OP] Lv.1`-`Lv.10`, Advanced at 12,000,
Expert at 14,000, and Master at 16,000.

The suggested-chart list normally retains the 1.0 estimated-difficulty ceiling above the player's
scoring rating and is additionally bounded by official folder: `floor(scoring rating) ±2`, never
below level 16. A Phoenix 1 personal best may bypass only the 1.0 ceiling when its own normalized,
grade-boundary result would improve the active Single, Double, or shared Overall Phoenix 2 top-50
pool. The default list and exact official-difficulty filters use the same five-level official-folder
window and order matching charts by projected Pumbility gain from highest to lowest.

Projected raw scores target the unweighted median (50th percentile) among all other players with a
similar ranks 11-30 projection rating and a normalized result on the exact chart. Phoenix 1 and Phoenix 2 observations are joined with Phoenix 2
precedence, calibrated to the Phoenix 2 score scale, and normalized with the Phoenix 2 chart catalog
and grade-and-plate formula. Observations that cannot be normalized are excluded. After excluding the
selected player, the search tries rating radii 0.2, 0.3, 0.4, and 0.5 seeking at least 20 peers. If
none succeeds, it repeats the radii seeking 10, then repeats seeking five. Every peer within the
narrowest successful radius participates in the ordinary median; peers are not truncated to the
support target or weighted by distance. Below five peers at the maximum radius, the player-balanced
nonlinear population response model is used.

Projected raw scores and the selected player's note-count-normalized Phoenix 1 personal best are
each truncated to the lower score boundary of their achieved Phoenix 2 letter grade. The higher
boundary sets the recommendation goal: for example, 982k targets SS and 992k targets SSS. A
Phoenix 1 personal best can supply the goal when the peer model has no estimate. The plate
distribution combines
Phoenix 2 player history with a held-out-tuned, capped Phoenix 1 prior and population smoothing;
Phoenix 2 wins for an overlapping player/chart observation. The projected plate is the weighted
median in the ordered Rough Game-to-Perfect Game ladder, with an exact 50% tie selecting the lower
plate. Expected Pumbility is calculated once from the displayed goal score's grade, that median
plate, and the chart mode's screenshot-validated Phoenix 2 projection formula. Projected gain is the
deterministic change from that same Pumbility value against the active Phoenix 2 top-50 pool,
including replacement of the number-50 chart. Single and Double use their independent mode pool;
Overall uses the shared S+D pool. Existing chart Pumbility and all current top-50 totals remain the
authoritative values supplied by Phoenix 2; Phoenix 1 Pumbility totals never enter that pool.

Co-op projections do not use the Singles/Doubles peer-rating model. The whole-number Co-op estimated
difficulty selects a monotonic base letter-grade goal, which a higher normalized Phoenix 1
grade-boundary result supersedes, while every goal uses a Fair Game plate. One base-goal
contribution from all 140 current charts clears
the 16,000 Co-op Rating `[CO-OP] Master` threshold with extra leeway. Projected gain is the nonnegative
increase over the player's current contribution on that chart, and Co-op Rating remains an all-chart
sum with no top-50 cutoff. Equal gains are ordered by the underlying continuous difficulty signal,
not the displayed whole-number difficulty. The goal-grade lookup is fixed by whole-number folder and
never rebalanced from catalog counts: for example, every difficulty-17 chart always targets AAA with
Fair Game, including charts added later. The merged population's raw nearest-rank q75 result remains provenance for
the adjusted conditional-q75 tier model rather than serving as the recommendation target.

The population models and frozen per-player inputs are rebuilt once in the daily background run.
Opening or selecting a player on `/recommendations` first renders any cached result for the active
mode, then requests
only that player's scores newer than the last successful player sync. The lightweight worker loads
the frozen model and the selected player's small input shard, recalculates the bounded filterable
chart pool plus up to 50 displayed recommendations, and replaces the page automatically. Other modes load lazily
when their tabs are opened and are cached by model generation and recommendation timestamp. Overall
loads its official-difficulty candidates one selected difficulty at a time. If the upstream request or worker
fails, the previous cached result remains visible with a warning. This keeps the interactive path
independent of the hundreds of player score endpoints and the population-wide model fitting.
Interactive refreshes have a rolling 60-second deduplication window and a queue concurrency cap
of four so independent workers cannot overwhelm the score API. Status reads do not cancel workers.
The browser shows a pending message after 30 seconds and stops active polling after five minutes;
the job continues independently. Worker logs include queue wait, model load, upstream fetch, merge, compute, publish, and
end-to-end timings for percentile monitoring.

The interactive path is guarded by `PLAYER_RECOMMENDATION_REFRESH_ENABLED`, which defaults to
disabled in source and is enabled explicitly in the production project after the all-player parity
check passes. While disabled, schema-3 runs build immutable shadow artifacts but do not replace the
stable schema-2 recommendation pointer. The next daily or protected administrator run after
activation promotes the new pointer. The previous schema-2 generation and at least two schema-3
generations (plus every schema-3 generation younger than 48 hours) remain available. Player state
and cached results are deleted during a promoted daily run when that player is no longer present in
the consented index.

Rollback uses the same `CRON_SECRET` as the protected analysis trigger:

```powershell
curl.exe -X POST "https://<backend>/api/recommendations/rollback?generationKey=<generation>" `
  -H "X-Analysis-Run-Secret: <CRON_SECRET>"
```

The endpoint verifies the target index and every required model/input shard before replacing the
stable pointer. Legacy schema-2 shards are never pruned unless
`PLAYER_RECOMMENDATION_PRUNE_LEGACY=true` is explicitly set for a promoted run.

To replace all Phoenix 1 data from scratch, run the capture, analysis, public publish, and private
seed once. The publish command replaces the stable, unversioned artifact paths only after building
the archive, manifest, and rerates successfully:

```powershell
npm run snapshot:phoenix1:rebuild
npm run analyze:phoenix1
npm run publish:phoenix1 -- "C:\path\to\PIU Phoenix 2 chart rerates & removals.xlsx"
npm run seed:phoenix1
```

For combined Next.js, Python-function, and in-process queue development, use `vercel dev`. A Python-only worker test can set `PIU_ANALYSIS_RAW_DIR` to an existing snapshot directory instead of configuring a live credential.

## Vercel configuration

The project is designed for the existing `pumbility-farmer.vercel.app` project using a standard Vercel deployment. It does not use a Sites workflow.

Configure these server-side variables:

- `PIU_SCORES_API_KEY` — required for live synchronization.
- `PUMBILITY_DATABASE_URL` — required transaction-pooler URL for PostgreSQL JSON, job, checkpoint, and publication state.
- `PUMBILITY_SUPABASE_URL` and `PUMBILITY_SUPABASE_SERVICE_ROLE_KEY` — required server-only access for private model artifacts; never expose either through `NEXT_PUBLIC_*`.
- `PUMBILITY_STORAGE_BUCKET` — private Supabase Storage bucket, normally `pumbility-artifacts`.
- `CRON_SECRET` — required; a sensitive random value of at least 16 characters used for the secured daily cron route.
- `JONATHAN_PASSWORD` — required for the unlinked `/jonathan` operator page. It is validated only by the Python service and must not use a `NEXT_PUBLIC_` prefix.
- `ANALYSIS_BOOTSTRAP_SAMPLES` — optional; defaults to 500.
- `PLAYER_RECOMMENDATION_REFRESH_ENABLED` — optional rollout switch; defaults to false in source and is set to true for the validated production rollout.
- `PLAYER_RECOMMENDATION_PRUNE_LEGACY` — optional destructive cleanup switch; defaults to false.
- `VERCEL_DEPLOY_WEBHOOK_SECRET` — optional compatibility secret only if an old project-scoped deployment webhook still targets `/api/deploy`.

The only daily cron in `vercel.json` refreshes Phoenix 2 and rebuilds the global recommendation model at `06:00 UTC`. The protected administrator trigger starts the same global workflow. Deployments do not start analysis. The five-minute failed-retry rule remains in place, while the one-hour successful-run cooldown is temporarily disabled. The global worker has an 800-second function backstop.

### Cost controls

The global fit runs only once per day. Interactive work runs only when the rollout switch is enabled,
is deduplicated for 60 seconds per player, and is capped at four concurrent queue consumers.
The browser shows pending after 30 seconds and stops active polling after five minutes while the
job continues; status reads do not cancel workers. Failed player tasks return a cached-safe failure instead of
requesting queue redelivery. Artifacts use compressed numeric surfaces and bounded generation
retention to limit Supabase Storage and database usage.

Before enabling the interactive switch, review the project under **Dashboard → Usage** and configure
**Team Settings → Billing → Spend Management**. For a strict $20-plan budget, set a small on-demand
spend threshold (for example, $1) with notifications; enable automatic production pausing only if a
hard $21 total ceiling is preferable to availability. Disable the switch to return to daily-only
global work. Deployment, environment activation, manual analysis triggers, and rollback are operator
actions and are never performed by the application automatically.

Old project-scoped Vercel account webhooks may still target `/api/deploy?mix=phoenix2`. The endpoint validates Vercel's HMAC-SHA1 `x-vercel-signature` and returns `202 ignored`; it never queues a model run. Phoenix 1 deployment events are rejected as archived.

Set the linked Vercel project's Framework Preset to **Services** and its Default Max Duration to **800 seconds**. The backend's generated Celery subscriber inherits that project default; `vercel.json` also applies 800 seconds explicitly to source-backed Python functions.

Never expose server-side secrets through a `NEXT_PUBLIC_` variable. The private snapshot allowlists
only player IDs, the consented Phoenix 2 username, analysis-required chart/score fields, and
per-player sync timestamps. It never stores game tags, API credentials, or other profile fields,
and no raw snapshot route exists. Recommendation responses use an opaque player key and never
return raw player IDs or complete score histories.

## Synchronization behavior

The daily global worker fetches the consented `/api/v2/players` list and the complete Phoenix 2 catalog. Six score workers share a 125 ms request-start limiter and any `Retry-After` backoff. Known players use their last successful app-sync checkpoint (`lastSyncedAtUtc`) minus seven days as the `recordedAfter` cutoff; the newest cached score does not determine this cutoff. Per the [PIUScores v2 API documentation](https://piuscores.arroweclip.se/swagger/index.html), `recordedAt` is when PIUScores wrote the record, not the play time. Newly imported old plays therefore qualify by their PIUScores write time. The overlap also recovers records with delayed visibility within seven days; older omissions require a full refresh or a complete selected-player refresh. New players receive a full fetch, and previously empty players are rechecked only after 24 hours. Revoked players are removed immediately. It then fits and serializes the population models once; it no longer computes every player's full recommendation candidate list.

Interactive player work is sent to the separate `player-recommendations` queue. Each job calls only
`/api/v2/players/<id>/scores`, fetches that player's complete best-score history so older omissions are repaired, merges best scores,
and evaluates that player against the current frozen model. The API returns a result immediately
when the same player and model were refreshed less than 60 seconds ago, so repeated opens and
browser refreshes do not create duplicate upstream work. Upstream `Retry-After` delays are honored;
those explicit rate-limit waits are outside the healthy-path latency target.

Valid rows are merged deterministically by player/chart within the selected version, retaining the best Pumbility/score. Players with no rows for that version are excluded. Phoenix 2 players need at least 50 valid Singles or 50 valid Doubles scores before that mode can influence scoring-difficulty analysis; the frozen Phoenix 1 source retains its historical 30-score minimum. Calibration and shrinkage are recalculated independently for each version and mode. No `minLevel` score filter is used.

## Verification

```bash
python -m unittest discover -s tests -v
npm run test:frontend
npm run verify:phoenix1-archive
npm run typecheck
npm run build
```

After creating an immutable staged Production deployment with `--prod --skip-domain`, smoke the
deployment without exposing the selected player key or response bodies. The fallback refresh is
explicitly authorized by the switch and is used only when every listed player cache returns 404:

```powershell
.\scripts\smoke_recommendation_deployment.ps1 `
  -Deployment "<deployment-id-or-immutable-url>" `
  -Label staged `
  -AllowRefreshFallback
```

The script emits only aggregate HTTP status, decoded/wire byte counts, and response-shape counts.
Omit `-AllowRefreshFallback` for a strictly read-only smoke.

The suite includes incremental merge/pruning/recheck/checkpoint tests, recommendation catalog and
Phoenix 2 precedence tests, serialized model round-trip and player-only refresh tests, shared
rate-limit tests, queue-state and cron tests, eager Celery
execution, optimized/full payload equivalence, JSON fallback handling, and a mocked 809-player
bounded-concurrency benchmark.

`tests/fixtures/production-chart-aggregates-20260807.json` contains all 1,294 chart-level aggregates captured from the public production API for the within-level methodology regression. Its schema is allowlisted and contains no player identifiers, raw scores, usernames, game tags, or credentials. Refresh it explicitly with:

```bash
python scripts/capture_public_analysis_fixture.py
```

For an authorized in-memory end-to-end check against the private current snapshot, run `scripts/validate_private_snapshot.py` through `vercel env run -e production`. The validator prints aggregate counts only and never persists raw rows.

## Limited-data presentation

The public Tier List and Recommendations UI count chart observations after deduplicating by player
name. A chart with fewer than 20 contributing players receives a **Limited data** warning; a chart
with 20 or more contributors has no evidence mark. This is a presentation-only rule. Stored payloads
retain the legacy `evidenceStatus` field for compatibility, and the Evidence filter is no longer
shown. Local one-player sample snapshots therefore display the limited-data warning.
