import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {resolvePumbilityPolicy,pumbilityReference} from "../lib/pumbility-policy.ts";
import {validateLocalTierPayload} from "../lib/local-analysis.ts";
import {hasMidpointCompression} from "../lib/tier-postprocessing.ts";
import {scoringTargetForPayload,projectScoringGoal} from "../lib/scoring-variants.ts";
import {chartEvidenceLines} from "../lib/tier-evidence-copy.ts";
import {tierChartDetails,tierBrowserPayload} from "../lib/tier-browser-payload.ts";
import type {AnalysisPayload} from "../lib/types.ts";
const p=JSON.parse(readFileSync(new URL("./fixtures/approved-tier-ratings.json",import.meta.url),"utf8")).candidate as AnalysisPayload;
test("production distinguishes averaging before and after doubling, including intervals", () => {
  const intervalMethod = "conditional-scoring-fixed-clearing-average-v1";
  const calculation = "(scoring difficulty + clearing difficulty) / 2 before rounding";
  const policy = {aggregation: "average", requiresBoth: true, calculation};
  const method = {
    tierMetrics: {pumbility: {...policy, version: 8}},
    finalAveragePumbility: {...policy, version: 1, method: "final-average-pumbility-v1", baseSchemaVersion: 161,
      localOnly: false, goals: ["general", "sssplus"], intervalMethod},
  };
  const general = {aggregation: "average", intervalMethod, estimatedDifficulty: 16.25, difficultyDelta: .75,
    effectBandRank: 7, effectBand: "Underrated", levelRank: 1, levelComparisonCharts: 1,
    difficultyCi95Low: 16, difficultyCi95High: 16.5, difficultyDeltaCi95Low: .5, difficultyDeltaCi95High: 1};
  const row = {level: 15, chartId: "d15", type: "Double",
    scoringVariants: {
      general: {estimatedDifficulty: 17, difficultyCi95Low: 16.5, difficultyCi95High: 17.5},
      sssplus: {estimatedDifficulty: 15.5},
    },
    tierMetrics: {clearing: {estimatedDifficulty: 15.5}, pumbility: general},
    pumbilityVariants: {general, sssplus: {...general, estimatedDifficulty: 15.5, difficultyDelta: 0,
      effectBandRank: 4, effectBand: "Medium", difficultyCi95Low: null, difficultyCi95High: null,
      difficultyDeltaCi95Low: null, difficultyDeltaCi95High: null}},
  };
  const value = {...p, relativeGroups: [], effectBands: [], singles: [], doubles: [row], summary: {method}};
  const payload = validateLocalTierPayload(value);
  const browser = tierBrowserPayload(payload);
  assert.equal(resolvePumbilityPolicy(browser)?.aggregation, "average");
  assert.equal(browser.doubles[0].tierMetrics?.pumbility.estimatedDifficulty, 16.25);
  assert.equal(browser.doubles[0].pumbilityVariants?.sssplus?.estimatedDifficulty, 15.5);
  const overflow = {version: 2, method: "double-outside-official-level-v2", stage: "after-pumbility-average",
    components: ["scoring", "clearing", "pumbility"], factor: 2, threshold: .5};
  const current = structuredClone({...value, summary: {method: {...method, tierOverflow: overflow}}});
  // D15 Scoring of 17 is 16.5 before doubling. Clearing of 15.5 puts the mean exactly at 16.
  assert.throws(() => validateLocalTierPayload(current), /point or band/);
  Object.assign(current.doubles[0].pumbilityVariants.general, {estimatedDifficulty: 16, difficultyDelta: .5,
    effectBandRank: 6, effectBand: "Very Hard", difficultyCi95Low: 15.875, difficultyCi95High: 16.25,
    difficultyDeltaCi95Low: .375, difficultyDeltaCi95High: .75});
  const updated = tierBrowserPayload(validateLocalTierPayload(current));
  assert.equal(resolvePumbilityPolicy(updated)?.averageBeforeOverflow, true);
  current.doubles[0].pumbilityVariants.general.difficultyCi95High = 16.5;
  assert.throws(() => validateLocalTierPayload(current), /interval/);
  current.summary.method.tierOverflow.stage = "after-calibration-before-pumbility";
  assert.throws(() => validateLocalTierPayload(current), /policy/);
  row.pumbilityVariants.sssplus.estimatedDifficulty = 16;
  assert.throws(() => validateLocalTierPayload(value), /point or band/);
  method.finalAveragePumbility.aggregation = "maximum";
  assert.equal(resolvePumbilityPolicy(payload), null);
});
test("production schema 162 resolves the maximum policy and retains the SSS+ target",()=>{
  const width=p.summary.method.scopedTierWidth as Record<string,unknown>;
  assert.equal(width.factor,.75);
  assert.equal(width.method,"scoped-final-component-width-v2");
  assert.equal(resolvePumbilityPolicy(p)?.aggregation,"centered-maximum");
  assert.equal(hasMidpointCompression(p),true);assert.equal(scoringTargetForPayload(p).goal,"sssplus");
  assert.equal(pumbilityReference("centered-maximum",25.1,25.3,-.2),25.1);
  assert.throws(()=>pumbilityReference("centered-maximum",25.1,25.3),/folder offset/);
});
test("production notes describe maximum centering and observed capped evidence in plain English",()=>{
  const chart=projectScoringGoal(p.singles.find(r=>r.tierMetrics?.clearing.observedAtCap&&r.tierMetrics.clearing.estimatedDifficulty!==null)!,"sssplus","pumbility");
  const lines=chartEvidenceLines(chart,"pumbility").join(" ");
  assert.match(lines,/starts with the higher rating, then centers this official level around S24.5/);
  assert.match(lines,/capped leaderboard.*remains provisional/);assert.doesNotMatch(lines,/uses their average/);
  assert.equal("centeredMaximumPumbilityBaseline" in tierChartDetails(p,chart.chartId)!.chart,false);
  assert.equal(resolvePumbilityPolicy(tierBrowserPayload(p))?.aggregation,"centered-maximum");
});
