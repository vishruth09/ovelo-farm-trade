/** Buyer cart kept on the device. Prices are re-validated by the server when the order is placed. */
import { useSyncExternalStore } from "react";
import type { Listing } from "./types";

export interface CartItem {
  listing_id: number;
  seller_id: number;
  seller_name: string;
  title: string;
  unit: string;
  price_per_unit: string;
  quantity: string;
  allows_delivery: boolean;
  allows_pickup: boolean;
  delivery_fee: string;
}

const KEY = "ovelo.cart";
let items: CartItem[] = (() => {
  try {
    return JSON.parse(localStorage.getItem(KEY) || "[]");
  } catch {
    return [];
  }
})();
let snapshot = { items };
const listeners = new Set<() => void>();

function save(next: CartItem[]) {
  items = next;
  snapshot = { items };
  localStorage.setItem(KEY, JSON.stringify(items));
  listeners.forEach((l) => l());
}

export const cart = {
  add(l: Listing, quantity: string) {
    const rest = items.filter((i) => i.listing_id !== l.id);
    save([
      ...rest,
      {
        listing_id: l.id, seller_id: l.seller_id, seller_name: l.seller_name, title: l.title, unit: l.unit,
        price_per_unit: l.price_per_unit, quantity, allows_delivery: l.allows_delivery, allows_pickup: l.allows_pickup,
        delivery_fee: l.delivery_fee,
      },
    ]);
  },
  setQty(id: number, quantity: string) {
    save(items.map((i) => (i.listing_id === id ? { ...i, quantity } : i)));
  },
  remove(id: number) {
    save(items.filter((i) => i.listing_id !== id));
  },
  removeSeller(sellerId: number) {
    save(items.filter((i) => i.seller_id !== sellerId));
  },
};

export function useCart() {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => snapshot,
  );
}
