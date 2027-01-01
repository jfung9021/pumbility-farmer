import { CENTERED_MAXIMUM_CALCULATION, FINAL_AVERAGE_INTERVAL, HALF_DOWNWARD_PUMBILITY_CALCULATION, resolvePumbilityPolicy } from "./pumbility-policy.ts";
import type { AnalysisPayload } from "./types";

type Obj = Record<string, any>;
const NS = "centeredMaximumPumbility";
const INTERVAL = "conditional-scoring-fixed-clearing-and-folder-centering-v1";

function need(value: unknown, message: string): asserts value {
  if (!value) throw new Error(message);
}
function same(a: any, b: any): boolean {
  if (typeof b === "number") return typeof a === "number" && Number.isFinite(a) && Math.abs(a - b) < 1e-8;
  if (a === b) return true;
  return !!a && !!b && typeof a === "object" && typeof b === "object" && Array.isArray(a) === Array.isArray(b)
    && Object.keys(a).length === Object.keys(b).length && Object.keys(b).every(key => key in a && same(a[key], b[key]));
}
function scaleOutsideLevel(value: number, level: number, factor: number): number {
  const boundary = Math.max(level, Math.min(level + 1, value));
  return boundary + (value - boundary) * factor;
}
function combine(s: number | null, c: number | null, average: boolean, overflowLevel?: number): number | null {
  need((s === null || Number.isFinite(s)) && (c === null || Number.isFinite(c)), "Pumbility component is not finite.");
  if (s === null || c === null) return null;
  if (overflowLevel !== undefined) {
    const mean = (scaleOutsideLevel(s, overflowLevel, .5) + scaleOutsideLevel(c, overflowLevel, .5)) / 2;
    return scaleOutsideLevel(mean, overflowLevel, 2);
  }
  return average ? (s + c) / 2 : Math.max(s, c);
}
function median(values: number[]): number | null {
  const sorted = values.toSorted((a, b) => a - b), middle = Math.floor(sorted.length / 2);
  return sorted.length === 0 ? null : sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}
function textCompare(a: string, b: string): number {
  const x = Array.from(a, c => c.codePointAt(0)!), y = Array.from(b, c => c.codePointAt(0)!);
  for (let i = 0; i < Math.min(x.length, y.length); i++) if (x[i] !== y[i]) return x[i] - y[i];
  return x.length - y.length;
}

export function validateCenteredMaximumPayload(payload: AnalysisPayload): AnalysisPayload {
  need(resolvePumbilityPolicy(payload)?.aggregation === "centered-maximum", "Centered maximum policy is unsupported.");
  return validateFinalPumbilityPayload(payload);
}

/** Independently check a complete aggregate without requiring private rollback copies. */
export function validateFinalPumbilityPayload(payload: AnalysisPayload): AnalysisPayload {
  const resolved = resolvePumbilityPolicy(payload);
  const aggregation = resolved?.aggregation;
  need(payload.schemaVersion === 162 && (aggregation === "average" || aggregation === "centered-maximum"),
    "Final Pumbility policy is unsupported.");
  const p = payload as unknown as Obj, average = aggregation === "average";
  const policy = p.summary.method[average ? "finalAveragePumbility" : NS];
  const half = !average && policy.version === 2;
  if (!average) need(same(policy.scope, ["Single", "Double"]) && policy.requiresBoth === true
    && same(policy.goals, p.schemaVersion === 162 ? ["general", "sssplus"] : ["general", "sss", "sssplus"])
    && policy.population === "all-finite-component-pairs-including-provisional"
    && policy.reference === "current-official-level-plus-0.5" && policy.filters === "frozen-full-official-folder"
    && policy.intervalMethod === INTERVAL
    && policy.calculation === (half ? HALF_DOWNWARD_PUMBILITY_CALCULATION : CENTERED_MAXIMUM_CALCULATION),
  "Centered maximum population or calculation differs.");
  const folders: Obj = {};
  for (const [key, mode] of [["singles", "Single"], ["doubles", "Double"]]) {
    folders[mode] = {};
    for (const level of new Set<number>(p[key].map((row: Obj) => row.level))) {
      const rows: Obj[] = p[key].filter((row: Obj) => row.level === level);
      const overflowLevel = resolved?.averageBeforeOverflow ? level : undefined;
      folders[mode][String(level)] = {};
      for (const goal of policy.goals) {
        const raw = rows.map(row => combine(row.scoringVariants[goal].estimatedDifficulty, row.tierMetrics.clearing.estimatedDifficulty, average, overflowLevel));
        let offset = 0, fullOffset = 0;
        if (!average) {
          const finite = raw.filter((value): value is number => value !== null), center = median(finite);
          fullOffset = center === null ? 0 : level + .5 - center;
          offset = half && fullOffset < 0 ? fullOffset * .5 : fullOffset;
          folders[mode][String(level)][goal] = {ratedCharts: finite.length, medianBefore: center,
            ...(half ? {fullOffset} : {}), offset};
        }
        const ranked = rows.filter((_, i) => raw[i] !== null).toSorted((a, b) =>
          a.pumbilityVariants[goal].estimatedDifficulty - b.pumbilityVariants[goal].estimatedDifficulty
          || textCompare(a.songName || "", b.songName || "") || textCompare(String(a.chartId), String(b.chartId)));
        const ranks = new Map(ranked.map((row, i) => [row.chartId, i + 1]));
        for (let i = 0; i < rows.length; i++) {
          const row = rows[i], metric = row.pumbilityVariants[goal], scoring = row.scoringVariants[goal];
          const value = raw[i] === null ? null : raw[i]! + offset, delta = value === null ? null : value - level - .5;
          const band = delta === null ? null : delta < -.5 ? 1 : delta < -.3 ? 2 : delta < -.1 ? 3 : delta <= .1 ? 4 : delta <= .3 ? 5 : delta <= .5 ? 6 : 7;
          need(same(metric.estimatedDifficulty, value) && same(metric.difficultyDelta, delta)
            && metric.effectBandRank === band && metric.effectBand === (band === null ? null : ["Overrated", "Very Easy", "Easy", "Medium", "Hard", "Very Hard", "Underrated"][band - 1]),
          "Pumbility point or band differs.");
          need(metric.aggregation === aggregation && metric.intervalMethod === (average ? FINAL_AVERAGE_INTERVAL : INTERVAL)
            && (average ? metric[NS] === undefined && metric.finalFolderCentering === undefined
              : same(metric[NS], {version: policy.version, unshiftedDifficulty: raw[i], ...(half ? {fullOffset} : {}), offset}))
            && metric.levelRank === (value === null ? null : ranks.get(row.chartId))
            && metric.levelComparisonCharts === (value === null ? null : ranked.length), "Pumbility row offset or rank differs.");
          for (const side of ["Low", "High"]) {
            const endpoint = value === null ? null : combine(scoring[`difficultyCi95${side}`] ?? null, row.tierMetrics.clearing.estimatedDifficulty, average, overflowLevel);
            const expected = endpoint === null ? null : endpoint + offset;
            need(same(metric[`difficultyCi95${side}`], expected) && same(metric[`difficultyDeltaCi95${side}`], expected === null ? null : expected - level - .5),
              "Pumbility conditional interval differs.");
          }
        }
      }
      for (const row of rows) need(same(row.tierMetrics.pumbility, row.pumbilityVariants.general), "Pumbility General aliases differ.");
    }
  }
  if (average) return payload;
  need(same(policy.folders, folders), "Centered maximum folder population or offset differs.");
  const declared = p.summary.method.tierMetrics?.pumbility;
  if (declared) need(declared.version === (half ? 7 : 6) && declared.aggregation === "centered-maximum"
    && declared.calculation === policy.calculation, "Centered maximum declared calculation differs.");
  return payload;
}
