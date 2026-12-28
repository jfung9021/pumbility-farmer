# New Phoenix 2 charts

The toggle includes charts introduced at launch and every chart added to Phoenix 2 later. This includes charts imported from RISE and new steps for older songs. The chart’s original game stays visible as provenance.

Use the Phoenix 2 catalog to record only the IDs of charts inherited at launch. Those have an `addedInVersion` of `1.00.0` and an `originalMix` other than `Phoenix2`. A new ID is automatically visible with the filter on. Song name, level changes, rerates and score availability do not determine membership.

The checked-in baseline is chart metadata. It needs updating only if the upstream catalog corrects launch data. To reconstruct it from a full catalog, run `python scripts/build_phoenix2_debut_charts.py --catalog PATH --captured-at ISO_TIMESTAMP`. The tier list keeps using the current published ratings and the existing per-mode search, level and BPM filters.

In the December 28 capture the 2,995 visible charts included 381 native debuts and 76 additions from RISE. These counts are a verification example and do not limit future releases.
