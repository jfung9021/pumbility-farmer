# Phoenix event scoring archive

Archived December 13, 2026 (JST). This is an inert, local-use archive. No event
page, API, navigation entry, build hook or recurring job is installed by merging
it. This entire directory is excluded from Vercel uploads in `.vercelignore`.

## Contents and scope

- `restore-local-page.patch`: the implemented page, scoring builder, eligibility
  and qualifier manifests, tests, implementation plan, two npm commands and the
  small export needed to reuse the website's tier bands. It applies to repository
  commit `01e60cc2dd2a7dbe248f9927067a398c1e552649`.
- `snapshot/`: the frozen aggregate generation `event-dd8e1ee7d79b0e246349444e`,
  with its index, chart ratings CSV and summary report. It contains no player
  records or individual score observations.
- `implementation-plan.md`: methodology, eligibility evidence and limitations.
- `manifest.json`: base commit, scope, snapshot counts and SHA-256 file hashes.

The provisional roster contains 80 Phoenix 1/Phoenix 2 debut-song variants and
592 charts (590 rated, two Unrated), covering S10–S24 and D10–D26. Songs in RISE
and songs currently requiring Premium are excluded; former Premium songs can
qualify. Eligibility remains a provisional preview pending the checks described
in the implementation plan.

General score difficulty uses Phoenix 2 submitted PIUScores results below level
20 and official Phoenix 2 leaderboards at level 20 and above. Each rated folder
has an arithmetic median of exactly its official level + 0.5. The saved page
groups charts by the website's tier bands and puts a centered X on artwork for
songs used in the [2026 FULLMODE qualifiers](https://fullmode.xyz/help).

## Restore for local use

Use a clean, disposable checkout of this archive commit. From its repository
root, run these PowerShell commands. Run the apply command only when
the preceding check succeeds. Do not commit the applied patch for deployment.

```powershell
git apply --check archive/phoenix-event-2026/restore-local-page.patch
git apply archive/phoenix-event-2026/restore-local-page.patch
npm ci
$env:PIU_LOCAL_ANALYSIS = "1"
$env:PIU_LOCAL_PHOENIX2_EVENT = "1"
$env:PIU_LOCAL_PHOENIX2_EVENT_DIR = (Resolve-Path archive/phoenix-event-2026/snapshot).Path
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Open `http://127.0.0.1:3000/local/phoenix2-event`. The restored page additionally
requires development mode and both flags; it returns 404 in production even if
the flags are set. Viewing the saved aggregate needs no private score captures.
Existing local checkouts with this feature already installed do not need the
patch; they can continue using their existing `.local-data` generation.

This archive commit keeps the base application's files intact. On newer commits,
`git apply --check` determines whether the patch still applies cleanly.

Rebuilding or changing the roster needs the original private input packs and
research captures under `.local-data`, which are intentionally not archived on
GitHub. The saved source retains its provisional-preview gate. Source timestamps
are frozen; this is not a live leaderboard or a recurring refresh.

## Verification before archiving

The restored implementation passed 13 Python tests, 11 frontend tests and the
repository TypeScript check on the recorded base. The tests include production
disablement, snapshot integrity, qualifier matching, tier-band boundaries and
the exact median convention. Archive verification also checks the saved hashes,
aggregate schema and folder medians. The archive-only production build must not
register `/local/phoenix2-event`.
