/**
 * Offline-first queue for daily farm records.
 *
 * Every record gets a client_ref (UUID) when it is created on the device. It is stored in localStorage first and
 * then pushed to POST /sync. The server de-duplicates by client_ref, so retries after a lost connection never
 * create duplicate records. Each item shows one of: pending → synced | failed.
 */
import { useSyncExternalStore } from "react";
import { api, newId } from "./api";
import { switchStore } from "./switch";

export type OpType = "mortality" | "birds" | "feed" | "water" | "environment" | "weight" | "cleaning" | "task_status" | "maintenance"
  | "daily_entry" | "issue_report" | "check_in" | "check_out";

export interface QueuedOp {
  client_ref: string;
  op_type: OpType;
  farm_id: number;
  payload: Record<string, unknown>;
  label: string;
  created_at: string;
  status: "pending" | "synced" | "failed";
  error?: string;
  attempts: number;
}

// While an admin views as a role or is logged in as a user, records queue in this tab only, under their own key,
// so nothing queued then is ever replayed under the admin's own account (or the reverse). Switching reloads the page.
const SWITCHED = !!(switchStore.support() || switchStore.viewAs());
const KEY = SWITCHED ? "ovelo.syncQueue.switched" : "ovelo.syncQueue";
const store: Storage = SWITCHED ? sessionStorage : localStorage;
let queue: QueuedOp[] = load();
const listeners = new Set<() => void>();
let flushing = false;

function load(): QueuedOp[] {
  try {
    const q = JSON.parse(store.getItem(KEY) || "[]") as QueuedOp[];
    const dayAgo = Date.now() - 86400_000;
    return q.filter((o) => o.status !== "synced" || new Date(o.created_at).getTime() > dayAgo);
  } catch {
    return [];
  }
}

function save() {
  store.setItem(KEY, JSON.stringify(queue));
  listeners.forEach((l) => l());
}

export function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useSyncQueue() {
  return useSyncExternalStore(subscribe, () => queue);
}

let onSynced: (farmId: number) => void = () => {};
export function setSyncedHandler(fn: (farmId: number) => void) {
  onSynced = fn;
}

/** Queue a record and try to send it right away. Resolves with the final status of this op. */
export async function enqueue(op: { op_type: OpType; farm_id: number; payload: Record<string, unknown>; label: string }) {
  const item: QueuedOp = {
    ...op,
    payload: { ...op.payload },
    client_ref: `web-${newId()}`,
    created_at: new Date().toISOString(),
    status: "pending",
    attempts: 0,
  };
  queue = [item, ...queue];
  save();
  await flush();
  return queue.find((q) => q.client_ref === item.client_ref)!;
}

export async function flush() {
  if (flushing || !navigator.onLine) return;
  const pending = queue.filter((q) => q.status === "pending");
  if (!pending.length) return;
  flushing = true;
  try {
    const res = await api<{ results: { client_ref: string; status: "synced" | "failed"; error?: string }[] }>("/sync", {
      method: "POST",
      body: {
        operations: pending.slice(0, 100).map((p) => ({
          client_ref: p.client_ref,
          op_type: p.op_type,
          farm_id: p.farm_id,
          payload: p.payload,
          client_created_at: p.created_at,
        })),
      },
    });
    const byRef = new Map(res.results.map((r) => [r.client_ref, r]));
    const farms = new Set<number>();
    queue = queue.map((q) => {
      const r = byRef.get(q.client_ref);
      if (!r) return q;
      if (r.status === "synced") farms.add(q.farm_id);
      return { ...q, status: r.status, error: r.error, attempts: q.attempts + 1 };
    });
    save();
    farms.forEach((f) => onSynced(f));
  } catch (e) {
    // Network/server problem: keep as pending, it will retry when back online.
    queue = queue.map((q) => (q.status === "pending" ? { ...q, attempts: q.attempts + 1, error: (e as Error).message } : q));
    save();
  } finally {
    flushing = false;
  }
}

export function retryFailed(ref: string) {
  queue = queue.map((q) => (q.client_ref === ref ? { ...q, status: "pending", error: undefined } : q));
  save();
  void flush();
}

export function discard(ref: string) {
  queue = queue.filter((q) => q.client_ref !== ref);
  save();
}

window.addEventListener("online", () => void flush());
setInterval(() => void flush(), 30_000);
