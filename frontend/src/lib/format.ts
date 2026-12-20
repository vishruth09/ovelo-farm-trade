const nf = new Intl.NumberFormat("en-IN");
const nf1 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const money0 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

type Num = string | number | null | undefined;
const n = (v: Num) => (v === null || v === undefined || v === "" ? null : Number(v));

/** Formatting helpers. A missing value is shown as an em dash — never as 0 (0 would be a fabricated number). */
export const fmt = {
  int: (v: Num) => (n(v) === null ? "—" : nf.format(Math.round(n(v)!))),
  num: (v: Num, digits = 1) => (n(v) === null ? "—" : (digits === 2 ? nf2 : nf1).format(n(v)!)),
  money: (v: Num) => (n(v) === null ? "—" : money.format(n(v)!)),
  money0: (v: Num) => (n(v) === null ? "—" : money0.format(n(v)!)),
  pct: (v: Num) => (n(v) === null ? "—" : `${nf2.format(n(v)!)}%`),
  kg: (v: Num) => (n(v) === null ? "—" : `${nf1.format(n(v)!)} kg`),
  date: (v: string | null | undefined) =>
    v ? new Date(v.length === 10 ? `${v}T00:00:00` : v).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—",
  dateTime: (v: string | null | undefined) =>
    v ? new Date(v).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—",
  ago: (v: string | null | undefined) => {
    if (!v) return "—";
    const s = (Date.now() - new Date(v).getTime()) / 1000;
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    return `${Math.floor(s / 86400)} d ago`;
  },
};

export const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
