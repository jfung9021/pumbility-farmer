export const PHOENIX2 = { key: "phoenix2", apiValue: "Phoenix2", label: "Phoenix 2" } as const;
export type MixInfo = typeof PHOENIX2;
export type MixKey = MixInfo["key"];
export const TIER_CONTRACT = "phoenix2-tiers-v1";

export function isPhoenix2(value: unknown): value is MixInfo {
  const mix = value as Partial<MixInfo> | null;
  return !!mix && mix.key === PHOENIX2.key && mix.apiValue === PHOENIX2.apiValue
    && mix.label === PHOENIX2.label && Object.keys(mix).length === 3;
}

export function isPhoenix2Tier(payload: { mix?: unknown; tierContract?: unknown }): boolean {
  return isPhoenix2(payload.mix) && payload.tierContract === TIER_CONTRACT;
}
