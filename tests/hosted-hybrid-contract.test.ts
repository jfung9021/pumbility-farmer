import assert from "node:assert/strict";
import test from "node:test";
import { readJsonResponse } from "../lib/api-response.ts";
import { AVERAGE_PUMBILITY_LOCAL_RESULTS_PATH, TIER_LOCAL_RESULTS_PATH, HYBRID_PUMBILITY_LOCAL_RESULTS_PATH,
  localAnalysisEnabled, localTierResultsPath, validateLocalTierPayload } from "../lib/local-analysis.ts";
import { applyAveragePumbility } from "../lib/pumbility-experiment.ts";
import { resolvePumbilityPolicy } from "../lib/pumbility-policy.ts";
import { hasMidpointCompression } from "../lib/tier-postprocessing.ts";
import type { AnalysisPayload } from "../lib/types.ts";
import { hybridTierFixture } from "./hybrid-tier-fixture.ts";

test("hosted48 response and declared policy work without local experiment flags", async () => {
  assert.equal(localAnalysisEnabled({}), false);
  const hosted = applyAveragePumbility(hybridTierFixture());
  const payload = await readJsonResponse<AnalysisPayload>(new Response(JSON.stringify(hosted), {status: 200}));
  assert.equal(payload.schemaVersion, 48);
  assert.equal(payload.mix.key, "phoenix2");
  assert.equal(resolvePumbilityPolicy(payload)?.aggregation, "average");
  assert.equal(hasMidpointCompression(payload), true);
  assert.equal(validateLocalTierPayload(payload).schemaVersion, 48);
  assert.equal(payload.singles[0].tierMetrics!.pumbility.estimatedDifficulty,
    (payload.singles[0].estimatedDifficulty! + payload.singles[0].tierMetrics!.clearing.estimatedDifficulty!) / 2);
});

test("local preview file selection cannot override the default without explicit local mode", () => {
  assert.equal(localTierResultsPath({}), TIER_LOCAL_RESULTS_PATH);
  assert.equal(localTierResultsPath({PIU_LOCAL_PUMBILITY_EXPERIMENT: "hybrid"}), TIER_LOCAL_RESULTS_PATH);
  assert.equal(localTierResultsPath({PIU_LOCAL_ANALYSIS: "0", PIU_LOCAL_PUMBILITY_EXPERIMENT: "average"}), TIER_LOCAL_RESULTS_PATH);
  assert.equal(localTierResultsPath({PIU_LOCAL_ANALYSIS: "1"}), TIER_LOCAL_RESULTS_PATH);
  assert.equal(localTierResultsPath({PIU_LOCAL_ANALYSIS: "1", PIU_LOCAL_PUMBILITY_EXPERIMENT: "average"}), AVERAGE_PUMBILITY_LOCAL_RESULTS_PATH);
  assert.equal(localTierResultsPath({PIU_LOCAL_ANALYSIS: "1", PIU_LOCAL_PUMBILITY_EXPERIMENT: "hybrid"}), HYBRID_PUMBILITY_LOCAL_RESULTS_PATH);
});
