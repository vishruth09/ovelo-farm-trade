import { useEffect, useRef, useState } from "react";
import { useT } from "../i18n";
import { post } from "../lib/api";
import { Button, DataTag, EmptyState, ErrorBox, Field, Loading } from "./ui";

export interface AssistantAnswer {
  answer: string;
  data_available: boolean;
  source: string;
  data_category?: string;
}

export const ASSISTANT_SUGGESTIONS = [
  "assistant.q.today", "assistant.q.attention", "assistant.q.birds", "assistant.q.feed", "assistant.q.maintenance",
  "assistant.q.expenses", "assistant.q.profit", "assistant.q.compare", "assistant.q.week",
];

/** The farm assistant conversation (POST /ai/assistant). Shown in the floating OVELO AI panel. */
export function AssistantChat({ farmId, compact }: { farmId: number; compact?: boolean }) {
  const t = useT();
  const [q, setQ] = useState("");
  const [log, setLog] = useState<{ q: string; a?: AssistantAnswer; err?: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  // a different farm means a different conversation
  useEffect(() => setLog([]), [farmId]);
  useEffect(() => {
    if (compact) endRef.current?.scrollIntoView({ block: "end" });
  }, [log, compact]);

  const ask = async (question: string) => {
    if (question.trim().length < 2 || busy) return;
    setBusy(true);
    setQ("");
    setLog((l) => [...l, { q: question }]);
    try {
      const a = await post<AssistantAnswer>("/ai/assistant", { farm_id: farmId, question });
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, a } : x)));
    } catch (e) {
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, err: (e as Error).message } : x)));
    } finally {
      setBusy(false);
    }
  };

  const suggestions = compact && log.length ? [] : compact ? ASSISTANT_SUGGESTIONS.slice(0, 5) : ASSISTANT_SUGGESTIONS;

  return (
    <div className={compact ? "ai-chat is-compact" : "ai-chat"}>
      <div className="chat" aria-live="polite">
        {!log.length && (compact ? <p className="ai-chat-empty">{t("assistant.empty")}</p> : <EmptyState icon="💬" title={t("assistant.empty")} />)}
        {log.map((m, i) => (
          <div key={i} className="chat-turn">
            <p className="chat-q">{m.q}</p>
            {m.a ? (
              <div className={`chat-a ${m.a.data_available ? "" : "unavailable"}`}>
                <p>{m.a.answer}</p>
                <small className="muted">
                  {m.a.data_available ? <DataTag kind={m.a.data_category || "actual"} /> : null} {t("assistant.source")}:{" "}
                  {m.a.source === "deterministic" ? t("assistant.fromRecords") : m.a.source}
                </small>
              </div>
            ) : m.err ? (
              <ErrorBox error={m.err} />
            ) : (
              <Loading label={t("assistant.thinking")} />
            )}
          </div>
        ))}
        <div ref={endRef} />
      </div>
      {suggestions.length > 0 && (
        <div className="chip-row">
          {suggestions.map((k) => (
            <button key={k} type="button" className="chip" onClick={() => ask(t(k))} disabled={busy}>
              {t(k)}
            </button>
          ))}
        </div>
      )}
      <form
        className="chat-input"
        onSubmit={(e) => {
          e.preventDefault();
          ask(q);
        }}
      >
        <Field label={t("assistant.ask")} value={q} onChange={(e) => setQ(e.target.value)} maxLength={500} placeholder={compact ? t("ask.placeholder") : undefined} />
        <Button type="submit" size="lg" loading={busy} disabled={q.trim().length < 2}>
          {t("assistant.send")}
        </Button>
      </form>
    </div>
  );
}
