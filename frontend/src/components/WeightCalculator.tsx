import { useEffect, useId, useRef, useState } from "react";
import { Calculator, X } from "lucide-react";
import { useT } from "../i18n";
import { fmt } from "../lib/format";
import { BREEDS } from "../lib/batchOptions";
import { estimateWeight, validateWeightInput, type WeightError } from "../lib/growth";
import { Button, Field, Select } from "./ui";

interface Props {
  chicks: string;
  breed: string;
  ageDays: number | null;
  onUse: (avgKgPerBird: number) => void;
}

/** Calculator icon button + popover that estimates expected live weight from a breed growth curve. */
export function WeightCalculator({ chicks, breed, ageDays, onUse }: Props) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const panelId = useId();
  const [v, setV] = useState({ chicks: "", breed: "", age: "", mortality: "4" });

  // Prefill from the form each time the popover opens.
  useEffect(() => {
    if (open) setV({ chicks: chicks || "", breed: breed || "", age: ageDays ? String(ageDays) : "", mortality: "4" });
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc, true);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc, true);
    };
  }, [open]);

  const input = { chicks: Number(v.chicks), breed: v.breed, ageDays: Number(v.age), mortalityPct: v.mortality === "" ? 4 : Number(v.mortality) };
  const err: WeightError | null = v.chicks === "" || v.age === "" ? null : validateWeightInput(input);
  const ready = v.chicks !== "" && v.age !== "" && !err;
  const r = ready ? estimateWeight(input) : null;

  return (
    <div className="calc" ref={ref}>
      <button type="button" className="field-tool" aria-label={t("calc.open")} title={t("calc.open")} aria-expanded={open} aria-controls={panelId} onClick={() => setOpen((o) => !o)}>
        <Calculator size={18} strokeWidth={1.75} aria-hidden />
      </button>
      {open && (
        <div className="calc-pop" id={panelId} role="dialog" aria-label={t("calc.title")}>
          <div className="calc-head">
            <strong>{t("calc.title")}</strong>
            <button type="button" className="icon-btn" aria-label={t("common.close")} onClick={() => setOpen(false)}>
              <X size={18} strokeWidth={1.75} aria-hidden />
            </button>
          </div>
          <div className="calc-grid">
            <Field label={t("calc.chicks")} type="number" min="1" inputMode="numeric" value={v.chicks} onChange={(e) => setV({ ...v, chicks: e.target.value })} error={err === "chicks" ? t("calc.err.chicks") : undefined} />
            <Select label={t("batch.breed")} value={v.breed} onChange={(e) => setV({ ...v, breed: e.target.value })} placeholder={t("calc.anyBreed")} options={BREEDS.map((b) => ({ value: b, label: b }))} />
            <Field label={t("calc.age")} type="number" min="1" max="120" inputMode="numeric" value={v.age} onChange={(e) => setV({ ...v, age: e.target.value })} hint={!ageDays ? t("calc.ageHint") : undefined} error={err === "age" ? t("calc.err.age") : undefined} />
            <Field label={t("calc.mortality")} type="number" min="0" max="99" step="0.1" inputMode="decimal" value={v.mortality} onChange={(e) => setV({ ...v, mortality: e.target.value })} error={err === "mortality" ? t("calc.err.mortality") : undefined} />
          </div>
          {r ? (
            <>
              <dl className="calc-result" aria-live="polite">
                <div><dt>{t("calc.avg")}</dt><dd>{r.avgKgPerBird.toFixed(3)} kg</dd></div>
                <div><dt>{t("calc.surviving")}</dt><dd>{fmt.int(r.survivingBirds)}</dd></div>
                <div><dt>{t("calc.total")}</dt><dd>{fmt.num(r.totalKg, 1)} kg</dd></div>
              </dl>
              <p className="calc-note">
                {t("calc.basis", { curve: r.curveName })}
                {r.usedFallback && v.breed ? ` ${t("calc.fallback")}` : ""}
                {r.clampedAge ? ` ${t("calc.clamped")}` : ""}
              </p>
              <Button type="button" size="sm" onClick={() => { onUse(r.avgKgPerBird); setOpen(false); }}>{t("calc.use")}</Button>
            </>
          ) : (
            <p className="calc-note">{t("calc.fillIn")}</p>
          )}
        </div>
      )}
    </div>
  );
}
