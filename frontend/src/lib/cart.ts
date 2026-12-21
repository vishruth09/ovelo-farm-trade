/**
 * Buyer cart, kept on the server so it follows the account across devices. Adding to the cart reserves nothing:
 * the server re-checks price, stock and minimum order on every read and again when the order is placed.
 *
 * Carts saved on this device by the earlier version are moved into the account once, then removed from the device.
 */
import { useEffect } from "react";
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { del, get, post, put } from "./api";

export type CartProblem = "unavailable" | "own_listing" | "restricted" | "over_stock" | "below_moq";

export interface CartLine {
  listing_id: number;
  seller_id: number;
  title: string;
  unit: string;
  category: string;
  quantity: string;
  price_per_unit: string;
  price_when_added: string;
  price_changed: boolean;
  line_total: string;
  min_order_qty: string;
  quantity_available: string;
  allows_delivery: boolean;
  allows_pickup: boolean;
  delivery_fee: string;
  problems: CartProblem[];
}

export interface CartGroup {
  seller_id: number;
  seller_name: string | null;
  items: CartLine[];
  subtotal: string;
  can_deliver: boolean;
  can_pickup: boolean;
  delivery_fee: string | null;
  total_with_delivery: string | null;
  ok: boolean;
}

export interface Cart {
  groups: CartGroup[];
  saved_for_later: CartLine[];
  count: number;
  problems: number;
  skipped?: number[];
}

const LEGACY_KEY = "ovelo.cart";
const KEY = ["cart"];

function legacyItems(): { listing_id: number; quantity: string }[] {
  try {
    const raw = JSON.parse(localStorage.getItem(LEGACY_KEY) || "[]");
    return Array.isArray(raw) ? raw.filter((i) => i && i.listing_id && i.quantity).map((i) => ({ listing_id: i.listing_id, quantity: String(i.quantity) })) : [];
  } catch {
    return [];
  }
}

/** The signed-in buyer's cart. Pass enabled=false for users who can't buy. */
export function useCart(enabled = true) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => get<Cart>("/buyer/cart"), enabled, staleTime: 15_000 });
  useEffect(() => {
    if (!enabled) return;
    const legacy = legacyItems();
    if (!legacy.length) return;
    localStorage.removeItem(LEGACY_KEY);
    post<Cart>("/buyer/cart/import", { items: legacy })
      .then((c) => qc.setQueryData(KEY, c))
      .catch(() => undefined);
  }, [enabled, qc]);
  return q;
}

function setter(qc: QueryClient) {
  return (c: Cart) => {
    qc.setQueryData(KEY, c);
    return c;
  };
}

export function cartActions(qc: QueryClient) {
  const set = setter(qc);
  return {
    put: (listing_id: number, quantity: string, saved_for_later?: boolean) =>
      put<Cart>("/buyer/cart/items", { listing_id, quantity, saved_for_later }).then(set),
    remove: (listing_id: number) => del<Cart>(`/buyer/cart/items/${listing_id}`).then(set),
    acceptPrice: (listing_id: number) => post<Cart>(`/buyer/cart/items/${listing_id}/reprice`).then(set),
    refresh: () => qc.invalidateQueries({ queryKey: KEY }),
  };
}
