/**
 * Minimal i18n: UI strings live in per-language JSON catalogues (src/i18n/<lang>.json), never in components.
 * English ships first; add hi.json / te.json / mr.json ... with the same keys to support more languages.
 */
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import en from "./en.json";

type Catalogue = Record<string, string>;
const catalogues: Record<string, Catalogue> = { en: en as Catalogue };
export const LANGUAGES: { code: string; label: string }[] = [{ code: "en", label: "English" }];

type Vars = Record<string, string | number | null | undefined>;
interface I18n {
  lang: string;
  setLang: (l: string) => void;
  t: (key: string, vars?: Vars) => string;
}

function interpolate(s: string, vars?: Vars) {
  if (!vars) return s;
  return s.replace(/\{(\w+)\}/g, (_, k) => (vars[k] === undefined || vars[k] === null ? "" : String(vars[k])));
}

export function translate(key: string, vars?: Vars, lang = "en"): string {
  const s = catalogues[lang]?.[key] ?? catalogues.en[key];
  if (s === undefined) {
    if (import.meta.env.DEV) console.warn(`[i18n] missing key: ${key}`);
    return key;
  }
  return interpolate(s, vars);
}

const Ctx = createContext<I18n>({ lang: "en", setLang: () => {}, t: (k, v) => translate(k, v) });

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState(() => localStorage.getItem("ovelo.lang") || "en");
  const setLang = useCallback((l: string) => {
    localStorage.setItem("ovelo.lang", l);
    document.documentElement.lang = l;
    setLangState(l);
  }, []);
  const t = useCallback((key: string, vars?: Vars) => translate(key, vars, lang), [lang]);
  const value = useMemo(() => ({ lang, setLang, t }), [lang, setLang, t]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useI18n = () => useContext(Ctx);
export const useT = () => useContext(Ctx).t;

/** Translate an enum value like "country_chicken" via "enum.country_chicken", falling back to a readable label. */
export function useEnumLabel() {
  const { t, lang } = useI18n();
  return (v: string | null | undefined) => {
    if (!v) return "";
    const key = `enum.${v}`;
    // Enum values come from the server; unknown ones fall back to a readable label without a missing-key warning.
    if (catalogues[lang]?.[key] === undefined && catalogues.en[key] === undefined) return v.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
    return t(key);
  };
}
