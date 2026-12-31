# Double the portion outside the official level

For an official level L the midpoint is L + 0.5. Leave a calibrated rating x
between L and L + 1 inclusive unchanged. Below L use L + 2 × (x − L).
Above L + 1 use L + 1 + 2 × (x − L − 1). A D22 rating of 21.9 becomes
21.8 and 23.1 becomes 23.2. Both 22.0 and 23.0 stay fixed.

1. Apply this rule once to the final General and SSS+ Scoring and Clearing
   values for Singles and Doubles, after the folder calibration curves. Map each
   confidence bound separately. Keep full precision, missing ratings, evidence,
   official levels, component ordering and Co-op intact.
2. Update the General alias, deltas, bands and cap defaults. Let the existing
   Pumbility step average the adjusted components, derive its intervals and
   rerank each folder. A changed component can move an in-range average.
3. Version the publication and retain reversible private evidence. Keep the
   previous generation readable. Validate earlier calibrations on their own
   scale and explain the final rule on the About page.
4. Test boundaries, both directions, intervals, missing data, replay and
   compatibility. Replay the saved production inputs and check every chart
   against the previous live ratings. Run the relevant tests and Next.js build.
5. Release through main and verify the production deployment. Run the tier-only
   publication on stored scores. Verify the live generation, chart details,
   component changes, Pumbility averages and unchanged Co-op ratings.
