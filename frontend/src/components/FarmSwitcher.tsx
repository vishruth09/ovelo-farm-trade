import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Check, ChevronDown, CircleCheck, LayoutGrid, Plus, Search, X } from "lucide-react";
import { useT } from "../i18n";
import { useFarm } from "../lib/farm";
import { fmt } from "../lib/format";
import type { Farm } from "../lib/types";

const SEARCH_AFTER = 5;

function place(f: Farm) {
  return [f.village, f.district].filter(Boolean).join(", ") || f.state || "";
}

function initials(name: string) {
  const words = name.trim().split(/\s+/).filter((w) => /[A-Za-z0-9]/.test(w[0]));
  return ((words[0]?.[0] || "") + (words[1]?.[0] || "")).toUpperCase() || "F";
}

function useIsMobile(query = "(max-width: 640px)") {
  const [m, setM] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return m;
}

/** Top-bar farm switcher: pill trigger, listbox panel (bottom sheet on phones), keyboard support and a toast on switch. */
export function FarmSwitcher({ canAddFarm }: { canAddFarm: boolean }) {
  const t = useT();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { farms, farm, farmId, setFarmId } = useFarm();
  const mobile = useIsMobile();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const [toast, setToast] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const id = useId();
  const showSearch = farms.length > SEARCH_AFTER;

  const list = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!s) return farms;
    return farms.filter((f) => [f.name, f.village, f.district, f.state].some((v) => v?.toLowerCase().includes(s)));
  }, [farms, q]);

  const close = (refocus = true) => {
    setOpen(false);
    setQ("");
    if (refocus) triggerRef.current?.focus();
  };

  const openPanel = () => {
    const i = farms.findIndex((f) => f.id === farmId);
    setActive(i < 0 ? 0 : i);
    setOpen(true);
  };

  // focus the search box or the list when the panel opens
  useEffect(() => {
    if (!open) return;
    const r = requestAnimationFrame(() => (showSearch ? searchRef.current : listRef.current)?.focus());
    return () => cancelAnimationFrame(r);
  }, [open, showSearch]);

  // close on outside click (desktop dropdown; the sheet has its own backdrop)
  useEffect(() => {
    if (!open || mobile) return;
    const onDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) close(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, mobile]);

  useEffect(() => {
    if (active >= list.length) setActive(Math.max(0, list.length - 1));
  }, [list.length, active]);

  useEffect(() => {
    if (!open) return;
    listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  useEffect(() => {
    if (!toast) return;
    const h = setTimeout(() => setToast(null), 2500);
    return () => clearTimeout(h);
  }, [toast]);

  const pick = (f: Farm) => {
    close();
    if (f.id === farmId) return;
    setFarmId(f.id);
    // refetch what is on screen for the new farm, without a page reload
    qc.invalidateQueries({ refetchType: "active" });
    setToast(t("farmSwitch.switched", { name: f.name }));
  };

  const go = (to: string) => {
    close(false);
    nav(to);
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      close();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(list.length - 1, a + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(0, a - 1));
    } else if (e.key === "Home" && e.target === listRef.current) {
      e.preventDefault();
      setActive(0);
    } else if (e.key === "End" && e.target === listRef.current) {
      e.preventDefault();
      setActive(list.length - 1);
    } else if (e.key === "Enter" && (e.target === listRef.current || e.target === searchRef.current)) {
      e.preventDefault();
      if (list[active]) pick(list[active]);
    }
  };

  if (!farms.length) return null;
  const current = farm || farms[0];
  const loc = place(current);
  const optionId = (i: number) => `${id}-opt-${i}`;

  const panel = (
    <div
      ref={panelRef}
      className={mobile ? "fs-sheet" : "fs-panel"}
      role="dialog"
      aria-modal={mobile || undefined}
      aria-label={t("farmSwitch.title")}
      onKeyDown={onKeyDown}
    >
      {mobile && (
        <div className="fs-sheet-head">
          <span className="fs-grab" aria-hidden />
          <h2>{t("farmSwitch.title")}</h2>
          <button type="button" className="icon-btn" onClick={() => close()} aria-label={t("common.close")}>
            <X size={20} strokeWidth={1.75} aria-hidden />
          </button>
        </div>
      )}
      {showSearch && (
        <div className="fs-search">
          <Search size={16} strokeWidth={1.75} aria-hidden />
          <input
            ref={searchRef}
            type="search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setActive(0);
            }}
            placeholder={t("farmSwitch.search")}
            aria-label={t("farmSwitch.search")}
            aria-controls={`${id}-list`}
            aria-activedescendant={list[active] ? optionId(active) : undefined}
            autoComplete="off"
          />
        </div>
      )}
      <p className="fs-label" id={`${id}-label`}>{t("farmSwitch.yourFarms")}</p>
      <ul
        ref={listRef}
        id={`${id}-list`}
        className="fs-list"
        role="listbox"
        tabIndex={showSearch ? -1 : 0}
        aria-labelledby={`${id}-label`}
        aria-activedescendant={list[active] ? optionId(active) : undefined}
      >
        {list.map((f, i) => {
          const selected = f.id === farmId;
          const where = place(f);
          return (
            <li
              key={f.id}
              id={optionId(i)}
              data-index={i}
              role="option"
              aria-selected={selected}
              className={`fs-option${selected ? " is-selected" : ""}${i === active ? " is-active" : ""}`}
              onMouseEnter={() => setActive(i)}
              onClick={() => pick(f)}
            >
              <span className="fs-avatar" aria-hidden>{initials(f.name)}</span>
              <span className="fs-text">
                <span className="fs-name" title={f.name}>{f.name}</span>
                {where && <span className="fs-loc">{where}</span>}
                <span className="fs-meta">
                  {t("farmSwitch.sheds", { n: fmt.int(f.shed_count) })}
                  {f.capacity_birds ? ` · ${t("farmSwitch.birds", { n: fmt.int(f.capacity_birds) })}` : ""}
                </span>
              </span>
              {selected && <Check className="fs-check" size={18} strokeWidth={2.25} aria-hidden />}
            </li>
          );
        })}
        {list.length === 0 && <li className="fs-none" role="presentation">{t("farmSwitch.noMatch")}</li>}
      </ul>
      {farms.length === 1 && canAddFarm && (
        <div className="fs-cta">
          <p>{t("farmSwitch.oneFarm")}</p>
        </div>
      )}
      <div className="fs-divider" role="separator" />
      <div className="fs-actions">
        <button type="button" className="fs-action" onClick={() => go("/farms")}>
          <LayoutGrid size={18} strokeWidth={1.75} aria-hidden /> {t("nav.allFarms")}
        </button>
        {canAddFarm && (
          <button type="button" className="fs-action is-primary" onClick={() => go("/farms/new")}>
            <Plus size={18} strokeWidth={2} aria-hidden /> {t("farmSwitch.add")}
          </button>
        )}
      </div>
    </div>
  );

  return (
    <div className="fs" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className={`fs-trigger${open ? " is-open" : ""}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`${t("nav.selectFarm")}: ${current.name}${loc ? `, ${loc}` : ""}`}
        title={t("farmSwitch.tip", { farm: loc ? `${current.name} · ${loc}` : current.name })}
        onClick={() => (open ? close() : openPanel())}
        onKeyDown={(e) => {
          if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
            e.preventDefault();
            openPanel();
          }
        }}
      >
        <span className="fs-trigger-avatar" aria-hidden>{initials(current.name)}</span>
        <span className="fs-trigger-text">
          <span className="fs-trigger-name">{current.name}</span>
          {loc && <span className="fs-trigger-loc">{loc}</span>}
        </span>
        <ChevronDown className="fs-caret" size={16} strokeWidth={1.75} aria-hidden />
      </button>
      {open && !mobile && panel}
      {open && mobile &&
        createPortal(
          <div className="fs-backdrop" onMouseDown={(e) => e.target === e.currentTarget && close()}>
            {panel}
          </div>,
          document.body,
        )}
      {toast &&
        createPortal(
          <div className="fs-toast" role="status" aria-live="polite">
            <CircleCheck size={18} strokeWidth={2} aria-hidden /> {toast}
          </div>,
          document.body,
        )}
    </div>
  );
}
