/** Broiler growth reference curves and the expected-weight calculator.
 *
 *  Values are approximate average live weight (kg, mixed sex) by age in days, rounded from published
 *  breeder performance targets. Real flocks vary with feed, climate and management, so every result is
 *  an ESTIMATE and is labelled that way in the UI. Between table days the weight is interpolated linearly. */

export type GrowthCurve = { day: number; kg: number }[];

export const GROWTH_TABLES: Record<string, GrowthCurve> = {
  "Cobb 500": [
    { day: 0, kg: 0.042 }, { day: 7, kg: 0.19 }, { day: 14, kg: 0.49 }, { day: 21, kg: 0.95 }, { day: 28, kg: 1.5 },
    { day: 35, kg: 2.12 }, { day: 42, kg: 2.75 }, { day: 49, kg: 3.33 }, { day: 56, kg: 3.85 },
  ],
  "Ross 308": [
    { day: 0, kg: 0.042 }, { day: 7, kg: 0.2 }, { day: 14, kg: 0.51 }, { day: 21, kg: 0.98 }, { day: 28, kg: 1.55 },
    { day: 35, kg: 2.2 }, { day: 42, kg: 2.85 }, { day: 49, kg: 3.45 }, { day: 56, kg: 3.95 },
  ],
  "Vencobb 400": [
    { day: 0, kg: 0.042 }, { day: 7, kg: 0.18 }, { day: 14, kg: 0.46 }, { day: 21, kg: 0.9 }, { day: 28, kg: 1.42 },
    { day: 35, kg: 2.02 }, { day: 42, kg: 2.62 }, { day: 49, kg: 3.15 }, { day: 56, kg: 3.62 },
  ],
};

export const DEFAULT_CURVE = "Cobb 500";
export const MAX_AGE_DAYS = 56;

/** The curve used for a breed name, and whether it is the breed's own curve or the Cobb 500 fallback. */
export function curveFor(breed: string | null | undefined): { name: string; curve: GrowthCurve; fallback: boolean } {
  const key = Object.keys(GROWTH_TABLES).find((k) => k.replace(/\s/g, "").toLowerCase() === (breed || "").replace(/\s/g, "").toLowerCase());
  return key ? { name: key, curve: GROWTH_TABLES[key], fallback: false } : { name: DEFAULT_CURVE, curve: GROWTH_TABLES[DEFAULT_CURVE], fallback: true };
}

/** Average live weight (kg) at an age, interpolated; ages beyond the table are clamped to its last day. */
export function weightAtDay(curve: GrowthCurve, day: number): number {
  if (!Number.isFinite(day) || day <= curve[0].day) return curve[0].kg;
  const last = curve[curve.length - 1];
  if (day >= last.day) return last.kg;
  const i = curve.findIndex((p) => p.day >= day);
  const a = curve[i - 1], b = curve[i];
  return a.kg + ((b.kg - a.kg) * (day - a.day)) / (b.day - a.day);
}

/** Whole days from placement to sale (null if either date is missing or the sale is not after placement). */
export function ageBetween(placementISO: string, saleISO: string): number | null {
  if (!placementISO || !saleISO) return null;
  const d = Math.round((Date.parse(saleISO) - Date.parse(placementISO)) / 86_400_000);
  return Number.isFinite(d) && d > 0 ? d : null;
}

export interface WeightInput {
  chicks: number;
  breed?: string | null;
  ageDays: number;
  mortalityPct?: number; // default 4
}

export interface WeightEstimate {
  curveName: string;
  usedFallback: boolean;
  clampedAge: boolean;
  avgKgPerBird: number; // rounded to 3 decimals
  survivingBirds: number;
  totalKg: number; // rounded to 1 decimal
}

export type WeightError = "chicks" | "age" | "mortality";

export function validateWeightInput(i: WeightInput): WeightError | null {
  if (!Number.isInteger(i.chicks) || i.chicks <= 0) return "chicks";
  if (!Number.isFinite(i.ageDays) || i.ageDays < 1 || i.ageDays > 120) return "age";
  const m = i.mortalityPct ?? 4;
  if (!Number.isFinite(m) || m < 0 || m >= 100) return "mortality";
  return null;
}

export function estimateWeight(i: WeightInput): WeightEstimate {
  const err = validateWeightInput(i);
  if (err) throw new Error(`invalid ${err}`);
  const { name, curve, fallback } = curveFor(i.breed);
  const avg = weightAtDay(curve, i.ageDays);
  const surviving = Math.round(i.chicks * (1 - (i.mortalityPct ?? 4) / 100));
  return {
    curveName: name,
    usedFallback: fallback,
    clampedAge: i.ageDays > curve[curve.length - 1].day,
    avgKgPerBird: Math.round(avg * 1000) / 1000,
    survivingBirds: surviving,
    totalKg: Math.round(avg * surviving * 10) / 10,
  };
}
