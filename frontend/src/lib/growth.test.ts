import { describe, expect, it } from "vitest";
import { ageBetween, curveFor, estimateWeight, GROWTH_TABLES, validateWeightInput, weightAtDay } from "./growth";

describe("growth tables", () => {
  it("are sorted by day with rising weights", () => {
    for (const curve of Object.values(GROWTH_TABLES)) {
      for (let i = 1; i < curve.length; i++) {
        expect(curve[i].day).toBeGreaterThan(curve[i - 1].day);
        expect(curve[i].kg).toBeGreaterThan(curve[i - 1].kg);
      }
    }
  });

  it("match the expected ranges at day 35 and 42", () => {
    for (const name of ["Cobb 500", "Ross 308", "Vencobb 400"]) {
      const c = GROWTH_TABLES[name];
      expect(weightAtDay(c, 35)).toBeGreaterThanOrEqual(2.0);
      expect(weightAtDay(c, 35)).toBeLessThanOrEqual(2.2);
      expect(weightAtDay(c, 42)).toBeGreaterThanOrEqual(2.6);
      expect(weightAtDay(c, 42)).toBeLessThanOrEqual(2.9);
    }
  });
});

describe("weightAtDay", () => {
  const c = GROWTH_TABLES["Cobb 500"];
  it("returns table values on table days", () => {
    expect(weightAtDay(c, 35)).toBe(2.12);
  });
  it("interpolates linearly between days", () => {
    // halfway between day 35 (2.12) and day 42 (2.75)
    expect(weightAtDay(c, 38.5)).toBeCloseTo(2.435, 6);
  });
  it("clamps below and above the table", () => {
    expect(weightAtDay(c, -3)).toBe(0.042);
    expect(weightAtDay(c, 80)).toBe(3.85);
  });
});

describe("curveFor", () => {
  it("matches breed names loosely", () => {
    expect(curveFor("ross308").name).toBe("Ross 308");
    expect(curveFor("Vencobb 400").fallback).toBe(false);
  });
  it("falls back to Cobb 500 for unknown or empty breeds", () => {
    expect(curveFor("Hubbard")).toMatchObject({ name: "Cobb 500", fallback: true });
    expect(curveFor(null).name).toBe("Cobb 500");
  });
});

describe("estimateWeight", () => {
  it("computes average, survivors and total", () => {
    const r = estimateWeight({ chicks: 5000, breed: "Cobb 500", ageDays: 42, mortalityPct: 4 });
    expect(r.avgKgPerBird).toBe(2.75);
    expect(r.survivingBirds).toBe(4800);
    expect(r.totalKg).toBe(13200);
    expect(r.usedFallback).toBe(false);
  });
  it("defaults mortality to 4%", () => {
    expect(estimateWeight({ chicks: 1000, ageDays: 35 }).survivingBirds).toBe(960);
  });
  it("flags fallback curves and clamped ages", () => {
    const r = estimateWeight({ chicks: 100, breed: "Arbor Acres", ageDays: 70, mortalityPct: 0 });
    expect(r).toMatchObject({ usedFallback: true, clampedAge: true, avgKgPerBird: 3.85, survivingBirds: 100 });
  });
  it("rejects invalid input", () => {
    expect(validateWeightInput({ chicks: 0, ageDays: 35 })).toBe("chicks");
    expect(validateWeightInput({ chicks: 10, ageDays: 0 })).toBe("age");
    expect(validateWeightInput({ chicks: 10, ageDays: 35, mortalityPct: 100 })).toBe("mortality");
    expect(() => estimateWeight({ chicks: -1, ageDays: 35 })).toThrow();
  });
});

describe("ageBetween", () => {
  it("counts whole days and rejects bad ranges", () => {
    expect(ageBetween("2026-12-01", "2027-01-12")).toBe(42);
    expect(ageBetween("2026-12-10", "2026-12-01")).toBeNull();
    expect(ageBetween("", "2026-12-01")).toBeNull();
  });
});
