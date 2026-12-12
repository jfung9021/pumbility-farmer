# One-time Phoenix 2 event scoring: local implementation plan

December 13, 2026 (JST). Implemented as a local provisional preview, subsequently expanded to Phoenix 1 and Phoenix 2 debut songs. The expansion section below supersedes the original Phoenix 2-only roster and counts. Final song eligibility remains subject to the documented evidence gates; the numerical method is unchanged.

## Requested contract

Create a frozen, local-only Scoring list for songs newly introduced in Phoenix 2 that are absent from Pump It Up RISE and are not Premium songs. Include current official S10–S24 and D10–D26 charts, inclusive. Classify eligibility at the **song** level, then select that song's eligible Singles/Doubles charts by stable chart UUID and current Phoenix 2 level.

Use Phoenix 2 PIUScores submitted best scores for levels 10–19 and Phoenix 2 official leaderboard scores for levels 20 and above. Restrict the score observations, player comparison histories, and calibration references to the same eligible event songs and chart ranges. Fit Singles and Doubles independently, and keep the two source populations independent. Phoenix 1 and RISE results must not enter an event fit.

The user confirmed **General score difficulty** during research. A specific SSS/SSS+ attainment list would require its own target model; the existing browser's default SSS+ selection must not silently select the event's meaning.

For every nonempty rated mode/official-level folder, the arithmetic median of the final full-precision ratings must equal official level + 0.5. Eligibility and numerical calibration are frozen before any browser filters. Missing scores remain unknown, and insufficient evidence remains visible as Unrated.

## Song eligibility and source evidence

Research findings and the final classification manifest are recorded with the research artifacts linked below. An official chart-video description by itself is insufficient: known Premium songs can have chart descriptions with no Premium marker. The song's announcement/BGA description and RISE linkage evidence must also be examined.

`mix=Phoenix2` describes the score source. `originalMix=Phoenix2` can describe a **chart** introduced in Phoenix 2 for an older RISE song. Neither is a song eligibility allowlist. Match exact song/variant identities, then record the chart UUIDs; do not join by fuzzy title or assume that a new Doubles chart makes a RISE song new.

The versioned manifest must record the eligibility cutoff, song identity and aliases, exact variant, debut evidence, RISE status, Premium status, official video IDs/URLs, short relevant description excerpts, fetch times, description hashes, decision, and reasons. An uncertain song stays in a review section and contributes no scores or anchors. Exclusions apply to the complete song, including later-added chart modes.

### Eligibility investigation

The bounded investigation inventoried 540 official-channel uploads, including 448 PHOENIX 2 titled videos, and captured one chart description for each of the 67 candidate song names plus 28 announcement/BGA/tracklist descriptions. All selected chart descriptions were verified against official channel ID `UC1zVbfSZSKz9r2AzF50l9sA`.

| Classification | Songs | Evidence |
| --- | ---: | --- |
| Steam Link exclusion | 29 | Explicit official-description marker: “Steam Link Exclusive Track” |
| Additional regular RISE imports | 8 | RISE song membership; these need not have Steam Link labels |
| Additional Premium exclusions | 3 | Supplemental Premium classifications; official descriptions omit the status |
| Candidate inclusion, pending final status check | 27 | No exact-title match in the frozen current PIUScores RISE catalog; Premium-negative status still needs verification |

The eight regular RISE imports are Assault TAXI, Bamboo, Can I friend you on Bassbook? lol, Crash-Landing Rendezvous, ELEVATE, L (PIU Edit), PHYSALIS and ULTRA SYNERGY MATRIX. The full known Premium blocklist is `::POINT_NEMO::`, L (PIU Edit), Legendary Dominion, PHYSALIS and QUATTUORUX; two already occur among the RISE exclusions.

For example, [Antique Serenade's official description](https://www.youtube.com/watch?v=NqwgLOHjU58) positively identifies Steam Link membership. [POINT_NEMO's chart description](https://www.youtube.com/watch?v=fEz0HR0VbII) does not establish Premium-negative status. Supplemental references identify [Legendary Dominion](https://wikiwiki.jp/piujpn/Legendary%20Dominion), [QUATTUORUX](https://wikiwiki.jp/piujpn/QUATTUORUX), [L (PIU Edit)](https://wikiwiki.jp/piujpn/L%20%28PIU%20Edit%29), and the [PHYSALIS/POINT_NEMO listing](https://en.wikipedia.org/wiki/List_of_Pump_It_Up_songs#Phoenix_2_(2026)). These supplemental sources are disclosed rather than described as official-description proof.

The 27 provisional songs are:

| | | |
| --- | --- | --- |
| 404 (New Era) | B3 | BANG BANG |
| BLAZOR | CALL ME BACK | DIE ANOTHER DAY |
| Digitalis | Do the Dance | Dreamchasers |
| Enjoy The Show | Falling Stars | Freedom Dive |
| Ghost Bloody Train | I DONT CARE | INFiNiTE ENERZY -Overdoze- |
| Mephitz | NEMONEMO | NightTheater |
| OVERNIGHT FLOWER | Passacaglia II | Punishment Restaurant |
| SUPER☆HARAGURO☆POP | Storm Chaser | T.B.H |
| The Last Rebellion | The Stranger | Until Defined |

The freshly read Phoenix 2 catalog contains 4,940 charts and 67 song names with at least one Phoenix 2-origin chart. The separately fetched RISE catalog contains 3,217 charts across 450 song names; none of the 27 candidate names matches exactly. This is evidence of absence from that captured mirror, not proof of complete official RISE coverage or alias equivalence. Review title aliases/variants and current machine Premium status before changing any candidate to final inclusion. This is the remaining **eligibility gate**, and it is separate from whether a local research preview can be implemented.

Authoritative research artifacts for these decisions: [JSON manifest](../output/phoenix2-event-plan-2026-12-13/eligibility-research.json) and [CSV roster](../output/phoenix2-event-plan-2026-12-13/eligibility-research.csv). Raw full descriptions stay in the ignored research directory. A production `config/` allowlist must be generated from reviewed decisions, not by copying the provisional list as confirmed.

### Existing score coverage

The provisional roster has **200 unique scoped chart UUIDs**: 109 Singles and 91 Doubles. The November 28 Phoenix 2 submitted snapshot contains 1,064 accounts and 129,268 rows across the complete catalog, so lower levels are available despite ordinary analysis starting at 16. Restriction to the event produces 13,548 valid nonbroken player/chart observations below 20. All 112 lower charts have at least five raw contributors, and 111 have at least ten; four-chart model eligibility can reduce those counts.

The initial October 11 official source, fetched October 17, contains 80 of the 88 target boards, 67 nonempty. A November high-level capture is newer but does not cover the entire event range. Neither should silently be combined into one fresh official generation.

The investigation therefore captured **all 88 target official boards** into a separate ignored research file. All are nonempty, contain at least ten observations, and pass Phoenix 2/unsupplemented provenance validation. They contain **25,952 scores** from one upstream snapshot, `2026-12-06T17:42:12.4946519+00:00` (December 7, 02:42 JST), fetched December 13 JST. **83 boards are possibly truncated**, and 1,554 records are exactly 1,000,000. Preserve all returned ties: board sizes can exceed 300, and one D20 board contains 323 rows. No score-availability blocker remains for the provisional roster.

| Official folder | S charts | D charts |
| --- | ---: | ---: |
| 10 | 6 | 1 |
| 11 | 5 | 3 |
| 12 | 6 | 2 |
| 13 | 4 | 0 |
| 14 | 3 | 2 |
| 15 | 10 | 2 |
| 16 | 11 | 10 |
| 17 | 7 | 4 |
| 18 | 15 | 10 |
| 19 | 4 | 7 |
| 20 | 11 | 10 |
| 21 | 12 | 5 |
| 22 | 10 | 11 |
| 23 | 4 | 8 |
| 24 | 1 | 10 |
| 25 | Out of scope | 5 |
| 26 | Out of scope | 1 |
| **Total** | **109** | **91** |

D13 is genuinely empty under this provisional roster. D10 has one chart. S24 and D26 each contain only OVERNIGHT FLOWER. Provided those charts have a supported fit, the required convention forces singleton folders to 10.5, 24.5 and 26.5 respectively. Those values express folder placement, not independent evidence that the lone chart is average difficulty.

See [source coverage](../output/phoenix2-event-plan-2026-12-13/candidate-data-coverage.json) for per-folder raw counts and source dates, and the [frozen source manifest](../output/phoenix2-event-plan-2026-12-13/data-source-manifest.json) for paths, endpoint parameters and hashes. These are provisional-roster counts; changing song eligibility requires rebuilding all affected fits and scales.

## Frozen input capture

Use an event-specific ignored directory, `.local-data/piu-scores/phoenix2-event/<generation>/`. Pin the eligibility manifest, rich catalog, submitted snapshot, per-chart official boards, all content hashes, source-specific dates, and method version. A frozen analysis may have different source dates, but must show them separately. Fetch errors are not empty boards.

Do not call the ordinary combined tier/recommendation builder to produce this list. Existing builders can merge Phoenix 1, use other songs for comparisons, require a minimum level of 16, or modify unrelated current artifacts. Reuse their low-level clients and validation helpers through event-specific adapters instead.

For submitted scores, validate the Phoenix 2 snapshot provenance, finite integer scores in [0, 1,000,000], nonbroken results, matching chart mode, and current catalog membership. Deduplicate each source account/chart to its maximum valid score. Levels 10–15 must be handled explicitly rather than inheriting `MIN_TARGET_LEVEL = 16`.

For official scores, request each eligible 20+ chart with `mix=Phoenix2` and `supplemented=false` on every attempt. Preserve and validate the returned mix, source date, supplementation flag, rank, cutoff, row count, and truncation status. Use within-Phoenix-2 stable official identities, with no guessed mapping to submitted accounts. Distinguish nonempty, empty, explicit missing board, absent chart, and failed/incomplete capture. No PIUScores fallback for a missing 20+ official board.

Reuse `official_scores.normalize_official_board` and snapshot validation, but supply the event's explicit target set. The ordinary official capture command selects S23+/D25+ and will miss required event boards. The ordinary official Scoring merger requires both Phoenix and Phoenix 2; bypass it. Upstream estimated `scoringLevel` values are not raw score evidence and must not enter this calculation.

Write complete immutable generation files before selecting the event generation. Subsequent browser loads only read that generation; they do not fetch scores, refit, or refresh upstream data. A later deliberate recapture creates another generation rather than changing this one-time list silently.

## General scoring model and declared scale

### Shared-player chart effects

Fit four independent blocks: Singles submitted 10–19, Doubles submitted 10–19, Singles official 20–24, and Doubles official 20–26. Use only each block's eligible event observations. Model the recorded best score as player ability minus chart cost. A higher cost means harder scoring.

Reuse the strict core of `official_player_scoring.fit_cross_level_player_comparisons`, which requires at least four distinct eligible charts per player. Within one player's history of n charts, each chart's comparison weights sum to one, with weight `1/(n-1)` for each other chart. Solve all chart effects jointly and fix the arbitrary additive offset deterministically. Do not reuse the legacy same-folder function's automatic reduction to a two-chart history.

Only the deterministic largest connected chart component supplies a common coordinate in that block. Other components remain Unrated with a specific reason. A chart needs at least five distinct model-eligible contributors for a point estimate; five to nine is Provisional and ten or more is supported on this criterion. Expose comparison-component size and chart contributor counts separately from raw board counts. Do not use official level as an ordering prior or add hand-picked chart overrides. No shrinkage is proposed for version one.

The bounded diagnostic compared this model with unadjusted chart medians on the same held-out observed records. Split by `sha256("20261213:<sourcePlayerId>:<chartId>") % 5 == 0`, train on the other records, require four remaining training charts, estimate ability from the training records, and clip predicted scores to the legal score range. The preliminary November-submitted/October-official capture gave:

| Block | Evaluated held-out records | Player-adjusted MAE | Raw chart median MAE |
| --- | ---: | ---: | ---: |
| Singles 10–19 | 1,715 | 9,743 points | 12,981 points |
| Doubles 10–19 | 876 | 7,879 points | 11,448 points |
| Singles 20–24, October source | 1,387 | 3,668 points | 4,188 points |
| Doubles 20–26, October source | 1,875 | 5,202 points | 6,109 points |

This supports player adjustment for prediction of observed best records. It does not validate missing attempts, the whole player population, or an absolute cross-level difficulty unit. The comparison is a fixed diagnostic, not repeated model tuning until desired chart ranks appear.

After the fresh 88-board capture, one affected official-only refit produced finite estimates for **all 38 Singles and 50 Doubles charts**, in one main component per mode, using 740 and 855 four-chart-eligible players respectively. The submitted fit supports all 71 Singles and 41 Doubles charts using 420 and 308 eligible players. Thus the provisional roster supports **all 200 chart point estimates**. No additional holdout tuning or lower-level refit was performed after the fresh capture.

### Why not directly reuse the full cross-level curve

The existing official exponential calibrator requires at least three supported folders, at least five reference charts per folder, and a first anchor at level 20. Direct reuse cannot cover the sparse lower event folders. A pooled linear score-points-per-level alternative also failed the relevant diagnostic: 13 of 45 eligible Singles lower-level median-cost slopes were nonpositive, and small slope estimates magnified ordinary differences into implausibly wide displayed ranges. Do not quietly force those medians into order or use only the positive slopes.

For this one-time list, use a declared **folder-relative scale** in the same design family as the repository's `submitted_sssplus_calibration.py`, without importing its target fit, later spread/tail policies, or source population. This gives the event a stable display scale while preserving the General model's measured chart order. Ratings in different official folders are anchored by convention; the data have not independently established their spacing, including across the 19/20 source boundary.

### Version-one numerical policy

For each independent mode/source block:

1. A reference chart must be a finite fitted chart in the main component with at least ten contributors. A reference folder needs at least three such charts.
2. Center each reference chart cost on the arithmetic median cost of its reference folder. Pool the absolute residuals across reference folders with **one vote per chart**. Require at least three reference folders and ten reference charts.
3. Let `Q` be the linearly interpolated 90th percentile of those absolute residuals. Require finite `Q > 1e-8`; otherwise the block has an unsupported scale and its numerical ratings remain null. Never borrow a scale from excluded songs, another source, or the other mode.
4. For every folder, let `m[L]` be the arithmetic median cost of **all finite eligible point estimates**, including Provisional estimates. Let `M = L + 0.5`. Calculate:

```text
widthFactor = 1.00 for S24 and D25–D26
widthFactor = 0.75 for other in-scope folders
preliminaryRating = M + 0.8 * widthFactor * (chartCost - m[L]) / Q
finalRating = preliminaryRating + M - median(preliminaryRatingsInFolder)
```

The 0.8 residual multiplier follows the existing shared-q90 calibration design; the width factors follow the current ordinary 75% policy and S24+/D25+ 100% local scope. Apply this event formula once to raw fitted costs. Do not run the ordinary combined postprocessing chain over its output. This is a frozen display convention, not a fitted conversion of score points into independently measured official levels.

The shared residual reference corresponds to a 0.6-point distance under ordinary width and 0.8 under full width. It does not force every folder to have the same spread, force any percentile rank to a rating, or clamp real chart outliers. Reference folders use ten-contributor charts, whereas final centering uses all finite eligible point estimates; keep these populations distinct and record both.

On the provisional roster and initial captures, the four Q values were approximately 8,951.69, 7,630.29, 7,713.97 and 9,921.46 score points for Singles submitted, Doubles submitted, Singles official and Doubles official. These are diagnostic results, **not constants to copy into code**. Recompute Q from the pinned event inputs after final eligibility/source selection.

The fresh official refit updated its Q values to **7,860.64 Singles** and **10,445.33 Doubles**, based on 37 and 49 reference charts. The lower-source values remain unchanged. Every nonempty rated folder in the fresh diagnostic has median exactly x.5; S24 and D26 remain forced singleton midpoints. These aggregate diagnostics demonstrate the proposed arithmetic; they are not a final event tier publication.

Folders with fewer than three rated charts borrow only their own block's shared scale and receive a small-folder caveat. Empty/all-Unrated folders have no median assertion. A singleton that otherwise meets evidence requirements is assigned M and explicitly marked “midpoint fixed by the one-chart folder.” For even folders, use the mean of the two middle full-precision values; ties stay tied. A folder recenter is the final numerical step, including after any future approved nonlinear transform.

Store full precision and use the existing one-decimal truncating formatter only for display. The median guarantee applies to stored values; the arithmetic median of truncated labels can differ. Display the exact full-precision folder median in the methodology/coverage panel so that the convention can be checked without inferring it from rounded cards.

### Uncertainty and source limitations

Keep truncation, support and uncertainty explicit. Official boards contain selected best scores and can be capped; no common-board correction recovers unobserved players or attempts. Submitted histories are also self-selected. The list estimates relative General scoring difficulty among observed records.

For interval support, implement a fixed 500-resample **whole-player bootstrap**, refitting effects, Q and final folder centering in every replicate. Freeze the base analysis's rated chart population and reference sets, and treat a disconnected or invalid-scale replicate as invalid. Require at least 400 valid block replicates to report a 95% interval; otherwise leave intervals unavailable and label the reason. Source observations and source-selection limitations remain conditional even under this bootstrap. A forced singleton midpoint does not imply zero uncertainty in the chart's underlying cost, so do not present its degenerate centered interval as high confidence.

The research fit deliberately ran without bootstrap intervals. The existing core's cached fixed-effect gap intervals are not full-refit uncertainty and must not be relabeled as such. If interval implementation is deferred, show no numeric CI and say so; do not invent one from contributor count. This does not prevent the first research preview, but the numerical interval feature must pass its affected checks before being enabled.

Reproduction and detailed formulas: [methodology notes](../output/phoenix2-event-plan-2026-12-13/methodology-notes.md), [bounded diagnostic script](../output/phoenix2-event-plan-2026-12-13/model_diagnostic.py), [initial candidate model diagnostic](../output/phoenix2-event-plan-2026-12-13/candidate-model-diagnostic.json), and [fresh official diagnostic](../output/phoenix2-event-plan-2026-12-13/fresh-official-model-diagnostic.json). Earlier `proxy-*`/`model_diagnostic.json` artifacts deliberately include excluded songs and must not be treated as the final event population.

## Implementation sequence

1. Resolve the stated eligibility gate and freeze the song/variant/UUID manifest. A clearly labeled provisional research preview may be built first, but must not claim final event eligibility.
2. Capture/pin the current rich catalog, the Phoenix 2-only submitted snapshot and all 88 currently provisional official target boards in an isolated event generation. If the roster changes, derive the target set again rather than assuming 88.
3. Implement strict adapters and the four source/mode fits. Export coverage and Unrated reasons before calculating ratings, then compute Q, width policy and final arithmetic-median centering. Record numerical method parameters and input hashes in the generation.
4. Add the local server loader and event page with a separate minimal schema. Reuse presentation helpers where compatible, show evidence and frozen dates, and verify all range endpoints and empty/singleton folders.
5. Run the focused acceptance checks below, build one reproducible frozen generation and perform one general review. Final deliverables are the local page, reviewed eligibility manifest, aggregate ratings/CSV and coverage report. Stop after directly relevant verification passes.

The planned builder should have explicit `capture`, `build`, and `report` stages, accept pinned input and generation paths, reject unresolved eligibility by default, and support a deliberately labeled provisional preview. Do not add the event builder to scheduled refreshes or publication commands. Existing verified research captures can seed the first generation after hash and source validation, avoiding redundant network requests.

Build the frozen provisional preview and launch it locally:

```powershell
npm run event:build
$env:PIU_LOCAL_ANALYSIS = "1"
$env:PIU_LOCAL_PHOENIX2_EVENT = "1"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Then open `http://127.0.0.1:3000/local/phoenix2-event`. Both local flags and development mode are required; production returns 404. `event:build` explicitly opts into the provisional roster. The underlying Python CLI rejects provisional eligibility without `--allow-provisional-preview`.

## Local page integration

Prefer a separate route, `/local/phoenix2-event`, over another overlay on the combined tier payload. The current combined schemas contain Clearing, Pumbility, target variants, and historical recovery stages that this event does not need.

Implementation files:

| File | Responsibility |
| --- | --- |
| `config/phoenix2-event-songs.json` | Reviewed song/variant decisions and official description evidence |
| `phoenix2_event_scoring.py` | Pure event adapters, score fitting, calibration, diagnostics and validation |
| `scripts/build_phoenix2_event_scoring.py` | Explicit capture/build/report stages with isolated paths |
| `lib/phoenix2-event.ts` | Small, separate, versioned aggregate-only browser contract |
| `lib/local-phoenix2-event.ts` | Server-only generation reader, hash checks and local availability guard |
| `app/local/phoenix2-event/page.tsx` | Server guard, validated artifact load, sanitized props |
| `app/local/phoenix2-event/event-tier-list.tsx` | Interactive Singles/Doubles folders, search, cards and details |
| `app/local/phoenix2-event/event-tier-list.module.css` | Existing visual conventions scoped to the event |

Require `NODE_ENV=development`, `PIU_LOCAL_ANALYSIS=1`, and `PIU_LOCAL_PHOENIX2_EVENT=1` before reading event artifacts. Return the framework's not-found result otherwise. Bind the dev server to `127.0.0.1`. Keep artifacts outside `public/`; expose only validated chart metadata, aggregate evidence, ratings and eligibility links. Raw account identities, score histories and credentials remain private.

The server page can pass the small sanitized event payload directly to its client component, so the first version needs no new public API or background job. A direct local URL is sufficient; production navigation and global tier selection need no changes.

Use the current jacket/BPM display conventions, numerical formatting and compact/list styles where their helpers accept the event's minimal types. Do not fabricate Clearing/Pumbility or SSS+ fields to satisfy a combined payload validator. Current Next.js 16.3 bundled Server/Client Component and Route Handler guides were inspected for this design.

Show Singles S10–S24 and Doubles D10–D26 controls even when a folder is empty. Inside each official folder, order finite ratings from easier to harder, break exact ties deterministically by song/variant/chart UUID, and place Unrated charts separately. Keep tied ratings tied. Empty folders explain whether they contain no eligible charts or no rated estimates.

Each chart detail should show its official level, fitted rating, evidence count, source/date, possible truncation, uncertainty status and eligibility evidence. The page header identifies the frozen generation and scoring goal. Search, BPM, level and layout controls filter existing values; they never recenter a selected subset.

## Verification and stopping rule

Implementation checks must exercise these actual invariants:

1. Song-level RISE/Premium exclusions, chart-origin versus song-origin distinctions, exact variants and both range endpoints.
2. Phoenix 2-only provenance; the strict source switch at 20; broken/duplicate/invalid records; empty versus failed boards; supplementation rejection; no missing-score zeros.
3. Excluded-song and Phoenix 1 fixtures cannot change the event's fit, player histories or scale.
4. Deterministic fitting, minimum contributors, disconnected charts, unsupported scale, and declared uncertainty behavior.
5. Odd/even/tied/singleton rated folders and preserved nulls; every final arithmetic median is level + 0.5 within 1e-10; filtering cannot change any stored rating.
6. Local-disabled/production route absence, sanitized props and independent generation paths.
7. A local UI smoke check for S10, S24, D10, D26, empty/Unrated folders, mobile layout and chart evidence.

Run focused Python and frontend tests, TypeScript checking, and the Next build for the implemented files. Run one offline rebuild against pinned inputs and compare numerical outputs, apart from declared generation timestamps. Confirm that existing combined tiers and private source captures were not overwritten. Pre-existing working-tree changes are outside this task.

Perform at most one general review after implementation. Repair a demonstrated regression once and rerun only its affected verification. Stop when the contract and directly relevant checks pass. This planning task does not deploy, publish, migrate a database, or start a recurring refresh.

## Research verification performed

The investigation validated the existing submitted snapshot's provenance, counts and SHA256 checksums; fetched fresh Phoenix 2 and RISE catalogs; checked exact candidate membership and unique chart identities; captured and validated all 88 official target boards from one upstream date; ran the fixed held-out observed-score comparison; and ran one fresh official-only fit with exact folder-median diagnostics. The final artifact consistency check covers the 27-song roster, 200 UUIDs, CSV/JSON agreement, per-mode/source counts and every finite folder's x.5 median.

At the planning stage, application checks were not run. The subsequent implementation verification is recorded below. Existing unrelated working-tree changes were left intact.

The proven unresolved dependency for a **final eligible event list** is current non-Premium status plus RISE alias/catalog completeness review. No score-data availability blocker remains on the provisional roster. Incidental observations retained without code changes: chart-origin metadata is unsuitable as a song filter, default tier builders have a level-16 floor and source-merging behavior, and the general tier browser defaults to SSS+ rather than the confirmed General event goal.

## Completed implementation and verification

The selected generation is `event-a5fce60e616897d089700a69`, under `.local-data/piu-scores/phoenix2-event/generations/`. Its `event.json`, `ratings.csv`, `report.json` and pinned input manifest contain the frozen results. The checked generation has **27 provisional songs, 200 rated charts, and exact x.5 medians in all 31 nonempty folders**. All 32 requested folders exist; D13 is empty. Offline rebuilding reproduced the same generation and CSV without upstream requests or changes to existing source captures.

The builder implements offline `capture`, `build` and read-only `report` stages. Capture validates and freezes the existing research inputs rather than silently fetching newer data. The local loader verifies the generation selector, payload SHA256, aggregate-only contract, score-source switch, numerical calibration and exact folder medians before sending data to the client. Confidence intervals are explicitly unavailable in version one.

Verified:

- Seven Python tests: strict source selection, best-score deduplication, broken/invalid observations, excluded-history invariance, support, sparse/empty/tied/even folders, flat scale, width scope and median preservation.
- Seven frontend/loader tests: event schema, private-field rejection, source and eligibility contradictions, calibration and median checks, immutable sorting/filtering, all three local guards, safe generation identity and checksum validation.
- `npm run typecheck` and `npm run build` passed. The build reported three warnings in existing official-comparison, Pro recommendation and skill-radar filesystem loaders; those unrelated files were not changed.
- A real production-server request returned **404**, with both event flags enabled, and contained no event payload.
- Desktop and 390-pixel mobile browser checks passed: S10/S24/D10/D26, empty D13, search and focal-BPM filtering without recentering, compact/detailed controls, evidence dialogs and Escape handling. No horizontal overflow or browser console errors were observed.

The local preview is usable now. The unresolved work is evidence verification for a final event roster; the page labels that limitation clearly. No production publication, deployment, database migration, scheduled job or changes to the ordinary tier list were performed.

## Phoenix 1 song expansion

The user confirmed that additions must be **songs that debuted in Phoenix 1**, rather than new Phoenix 1 charts on older songs, and that only **current Phoenix 2 Premium restrictions** count. Former Phoenix 1 Premium songs may enter when they are now normal-access and absent from RISE. The original RISE exclusion remains in force, including Short Cut arrangements of a base song already present in RISE.

The expanded eligibility set contains **53 Phoenix 1 song variants and 27 Phoenix 2 song variants**, totaling **80 variants and 592 in-range charts**: 336 submitted-source charts below 20 and 256 official-source charts at 20+. D13 now contains seven charts: ALiVE; Galaxy Collapse; Dancing; wither garden; Soldiers (TANO*C W TEAM RED ANTHEM); Simon Says, EURODANCE!! (feat. Sara☆M); and FLVSH OUT. The generation is the authoritative per-chart roster.

Selection uses positive song-debut evidence and exact UUIDs, rather than treating a chart's `originalMix` as the song's debut. In particular, a metadata error on Storm's low chart must not cause its four in-range Phoenix 1 charts to be omitted. Short Cut variants whose base songs predate Phoenix 1 remain ineligible, and 11 new Short Cut candidates are excluded because their base songs are in RISE.

The three former Premium Phoenix 1 songs newly eligible after the RISE exclusion are Crimson Hood, Extreme Music School 2nd period feat. Nanahira, and TRICKL4SH 220. The other former Premium titles are already excluded by RISE membership. The historical Premium status is recorded as evidence, without turning it into a current restriction.

Scores still come exclusively from **Phoenix 2**: submitted results below 20, official unsupplemented boards at 20+. The current Phoenix 1 song selection does not admit Phoenix 1 score histories. All chart effects, eligible-player panels, reference residual scales and final medians are recomputed across the expanded eligible song pool. Optional `songDebutMix` metadata in each chart distinguishes song origin from the score source, while older generations remain readable.

A default build now rejects an eligibility config that differs from its frozen input pack and instructs the operator to run an explicit `--stage capture`. An explicit historical `--input-pack` remains available for reproduction. Existing generations and the active selector remain intact until a complete replacement generation has been built and validated.

The source investigation captured a same-week superset of 292 official boards, reusing the original 88 and fetching 204 additional boards. Only the 256 boards belonging to the final eligible roster may contribute to the recalculation. Removed candidates require no new network fetch. The current snapshot date remains December 6 UTC / December 7 JST. Private captures and aggregate coverage are isolated under `.local-data/phoenix-event-expansion/` and `output/phoenix-event-expansion-2026-12-13/`.

The selected expanded generation is **`event-dd8e1ee7d79b0e246349444e`**. All 592 charts are present, **590 are rated**, and Catastrophe S12 and Perpetual S12 remain Unrated because each has only three eligible model contributors. Every one of the **32 folders has a rated median of exactly x.5**, and all seven D13s are rated. The combined fit changed 199 of the original 200 chart ratings, confirming that the added songs changed player comparisons and calibration rather than merely being appended.

The exact frozen official subset contains 256 nonempty boards and 70,044 observations; the below-20 pool contains 20,800 valid submitted player/chart observations on 336 charts. The [final coverage](../output/phoenix-event-expansion-2026-12-13/final-coverage.json), [source manifest](../output/phoenix-event-expansion-2026-12-13/source-manifest-final.json), and [eligibility expansion](../output/phoenix-event-expansion-2026-12-13/eligibility-expansion.json) record the pinned evidence and decisions. Existing generations and original raw captures were preserved.

Expansion verification passed: **13 Python tests, eight frontend/loader tests, TypeScript checking and the Next build**. A reproducible Windows rename failure received one focused repair with bounded retry, followed by its affected verification; no scoring formula changed. Offline repeat generation and CSV/hash verification passed. Browser verification displayed the expanded 592-chart roster, seven D13s, Phoenix 1 song-origin evidence alongside Phoenix 2 score provenance, and unchanged 13.5 median while filtering D13 to one chart. No browser console errors were observed. The same three unrelated filesystem tracing warnings remained in the build and were not acted upon. No further review or source fetch is required for this local preview.
