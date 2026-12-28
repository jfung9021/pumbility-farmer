import { displayBpmRange, focalBpm, type SongBpm } from "./song-bpm.ts";
import launchCatalog from "../config/phoenix2-debut-charts.json" with { type: "json" };

export type BpmRange = { min: number; max: number };
type ChartBpm = SongBpm;
// The catalog records chart identity at launch, independent of song or game of origin.
// A chart first added in a later update automatically qualifies, even after this build.
const inheritedAtLaunch = new Set(launchCatalog.inheritedChartIds);

export function matchesTierPhoenix2Debut(chart: { chartId: string; originalMix?: string }, selected: boolean): boolean {
  return !selected || (Boolean(chart.chartId) && !inheritedAtLaunch.has(chart.chartId));
}

export function matchesTierLevel(chart: { level: number; type: string }, selected: string): boolean {
  if (selected === "All") return true;
  if (selected === "20+") return chart.type !== "CoOp" && chart.level >= 20;
  return chart.level === Number(selected);
}

export function chartBpmRange(chart: ChartBpm): BpmRange | null {
  return displayBpmRange(chart);
}

export function tierBpmBounds(charts: ChartBpm[]): BpmRange | null {
  const bpms = charts.map(focalBpm).filter((bpm): bpm is number => bpm !== null);
  if (!bpms.length) return null;
  const min = Math.floor(Math.min(...bpms));
  const max = Math.ceil(Math.max(...bpms));
  return { min, max: Math.max(min + 1, max) };
}

export function matchesTierBpm(chart: ChartBpm, selected: BpmRange | null): boolean {
  if (!selected) return true;
  const bpm = focalBpm(chart);
  return bpm !== null && bpm >= selected.min && bpm <= selected.max;
}

export function clampBpmRange(range: BpmRange, bounds: BpmRange): BpmRange {
  const min = Math.max(bounds.min, Math.min(range.min, bounds.max));
  return { min, max: Math.max(min, Math.min(range.max, bounds.max)) };
}

export function formatTierScore(score: number): string {
  return `${Math.floor(score / 1000)}k`;
}
