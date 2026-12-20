import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { useT } from "../i18n";
import { useFarm } from "../lib/farm";
import { AssistantChat } from "./AssistantChat";

/** Floating OVELO AI circle (bottom-right on every page) that opens the farm assistant as a panel. */
export function AiFab() {
  const t = useT();
  const { farm } = useFarm();
  const [open, setOpen] = useState(false);
  const [used, setUsed] = useState(false); // keep the chat mounted after first open so the conversation survives closing
  const fabRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const openPanel = () => {
    setUsed(true);
    setOpen(true);
  };

  const close = () => {
    setOpen(false);
    fabRef.current?.focus();
  };

  // other screens (e.g. the vet dashboard's quick action) can open the assistant
  useEffect(() => {
    const onOpen = () => openPanel();
    window.addEventListener("ovelo:open-ai", onOpen);
    return () => window.removeEventListener("ovelo:open-ai", onOpen);
  }, []);

  useEffect(() => {
    if (!open) return;
    const r = requestAnimationFrame(() => panelRef.current?.querySelector<HTMLInputElement>(".chat-input input")?.focus());
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      cancelAnimationFrame(r);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  // the assistant needs a farm
  if (!farm) return null;
  const label = t("aiFab.label");

  return (
    <>
      {used && (
        <div
          ref={panelRef}
          className={`ai-panel${open ? " is-open" : ""}`}
          role="dialog"
          aria-modal="false"
          aria-labelledby="ai-panel-title"
          hidden={!open}
        >
          <header className="ai-panel-head">
            <img src="/brand/ovelo-ai-64.png" alt="" width={28} height={28} />
            <div className="ai-panel-title">
              <h2 id="ai-panel-title">{t("aiFab.title")}</h2>
              <small>{farm.name}</small>
            </div>
            <button type="button" className="icon-btn" onClick={close} aria-label={t("common.close")}>
              <X size={20} strokeWidth={1.75} aria-hidden />
            </button>
          </header>
          <p className="ai-panel-note">{t("assistant.note")}</p>
          <div className="ai-panel-body">
            <AssistantChat farmId={farm.id} compact />
          </div>
        </div>
      )}
      <div className={`ai-fab-wrap${open ? " is-hidden" : ""}`}>
        <button type="button" className="ai-fab-label" tabIndex={-1} aria-hidden onClick={openPanel} title={t("aiFab.tip")}>
          {label}
        </button>
        <button
          ref={fabRef}
          type="button"
          className="ai-fab"
          aria-label={`${label}: ${t("aiFab.tip")}`}
          aria-expanded={open}
          aria-haspopup="dialog"
          title={t("aiFab.tip")}
          onClick={openPanel}
        >
          <span className="ai-fab-glow" aria-hidden />
          <img src="/brand/ovelo-ai.png" alt="" width={56} height={56} />
        </button>
      </div>
    </>
  );
}
