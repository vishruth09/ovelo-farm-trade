export type Role = "farm_owner" | "farm_manager" | "worker" | "veterinarian" | "buyer" | "seller" | "admin";

export interface User {
  id: number;
  full_name: string;
  has_password?: boolean;
  google_linked?: boolean;
  email: string | null;
  phone: string | null;
  email_verified_at: string | null;
  phone_verified_at: string | null;
  preferred_language: string;
  roles: Role[];
  permissions: string[];
  created_at: string;
  /** Set while an admin views as a role ("view_as") or is logged in as this user ("impersonate"). */
  switch?: { mode: "view_as" | "impersonate"; role: Role | null; farm_id: number | null; real_admin_id: number; real_admin_name: string; expires_at: string | null } | null;
  /** The signed-in admin may use View as / Log in as. */
  can_switch?: boolean;
}

export interface Farm {
  id: number;
  owner_id: number;
  name: string;
  poultry_type: string;
  farm_type: string;
  status: string;
  address: string | null;
  village: string | null;
  district: string | null;
  state: string | null;
  pincode: string | null;
  contact_name: string | null;
  contact_phone: string | null;
  capacity_birds: number | null;
  area_sq_m: string | null;
  operating_notes: string | null;
  version: number;
  my_role: "owner" | "manager" | "worker" | "veterinarian" | "admin";
  shed_count: number;
  active_batches: number;
  can_view_finance: boolean;
}

export interface Shed {
  id: number;
  farm_id: number;
  name: string;
  capacity_birds: number;
  length_m: string | null;
  width_m: string | null;
  housing_type: string | null;
  status: string;
  notes: string | null;
  version: number;
  current_batch: { id: number; code: string; age_days?: number } | null;
}

export interface BatchStats {
  chicks_placed: number;
  age_days: number;
  mortality_total: number;
  mortality_today: number;
  mortality_7d: number;
  birds_sold: number;
  birds_culled: number;
  live_birds: number;
  mortality_pct: string;
  feed_received_kg: string;
  feed_consumed_kg: string;
  feed_stock_kg: string;
  feed_consumed_today_kg: string;
  water_today_litres: string | null;
  latest_avg_weight_kg: string | null;
  latest_weight_date: string | null;
  fcr: string | null;
  fcr_basis: "actual" | "estimated" | null;
  expected_feed_today_kg: string | null;
}

export interface Batch {
  id: number;
  farm_id: number;
  shed_id: number;
  shed_name: string;
  code: string;
  batch_type: "company" | "independent";
  contract_type?: "integration" | "own" | "leased";
  company_name?: string | null;
  growing_charge_per_kg?: string | null;
  lease_rent_amount?: string | null;
  status: string;
  breed: string | null;
  chicks_placed: number;
  placement_date: string;
  expected_end_date: string | null;
  actual_end_date: string | null;
  company_id: number | null;
  contract_id: number | null;
  expected_mortality_pct: string | null;
  expected_final_weight_kg: string | null;
  expected_sale_price_per_kg: string | null;
  expected_feed_per_bird_g_day: string | null;
  notes: string | null;
  version: number;
  stats: BatchStats;
}

export interface Alert {
  id: number;
  farm_id: number | null;
  shed_id: number | null;
  batch_id: number | null;
  category: string;
  priority: "critical" | "high" | "medium" | "low" | "info";
  title: string;
  message: string;
  status: string;
  occurrences: number;
  first_seen_at: string;
  last_seen_at: string;
  acknowledged_at: string | null;
}

export interface Task {
  id: number;
  farm_id: number;
  shed_id: number | null;
  batch_id: number | null;
  title: string;
  description: string | null;
  category: string;
  priority: string;
  status: "pending" | "in_progress" | "completed" | "verified" | "cancelled";
  due_date: string | null;
  recurrence: string;
  recurrence_parent_id: number | null;
  completion_note: string | null;
  worker_ids: number[];
}

export interface Listing {
  id: number;
  product_id: number;
  seller_id: number;
  title: string;
  description: string | null;
  category: string;
  unit: string;
  price_per_unit: string;
  currency: string;
  quantity_available: string;
  min_order_qty: string;
  audience: string;
  allows_delivery: boolean;
  allows_pickup: boolean;
  delivery_fee: string;
  district: string | null;
  state: string | null;
  status: string;
  moderation_note: string | null;
  version: number;
  seller_name: string;
  seller_badges: string[];
  seller_rating: { average: string | null; reviews: number; completed_orders?: number } | null;
  subcategory?: string | null;
  attributes?: Record<string, string> | null;
  restricted?: boolean;
  created_at?: string;
  updated_at?: string | null;
  saved?: boolean;
  mine?: boolean;
  available?: boolean;
}

export interface CategoryAttr {
  key: string;
  label: string;
  type: "text" | "number" | "select";
  unit?: string;
  options?: string[];
}

export interface MarketCategory {
  code: string;
  name: string;
  restricted: boolean;
  restriction_note: string | null;
  attributes: CategoryAttr[];
  is_active: boolean;
  sort_order?: number;
  active_listings?: number;
  children: MarketCategory[];
}

export interface Order {
  id: number;
  order_number: string;
  buyer_id: number;
  seller_id: number;
  status: string;
  payment_status: string;
  delivery_status: string;
  fulfillment: "delivery" | "pickup";
  delivery_address: string | null;
  buyer_note: string | null;
  subtotal: string;
  delivery_fee: string;
  total: string;
  currency: string;
  created_at: string;
  completed_at: string | null;
  items: { id: number; listing_id: number; product_name: string; unit: string; quantity: string; unit_price: string; line_total: string }[];
  history: { from: string | null; to: string; reason: string | null; at: string }[];
  my_role: "buyer" | "seller" | "admin";
  allowed_actions: string[];
  counterparty_name: string;
  payment: Payment | null;
  reviewed: boolean;
}

export interface Payment {
  id: number;
  provider: string;
  provider_reference: string;
  status: string;
  amount: string;
  method: string | null;
  checkout_url?: string | null;
  metadata?: Record<string, unknown> | null;
}

export interface Meta {
  poultry_types: string[];
  farm_types: string[];
  expense_categories: string[];
  revenue_categories: string[];
  inventory_categories: string[];
  product_categories: string[];
  units: string[];
  cleaning_areas: string[];
  water_issues: string[];
  sensor_types: string[];
  task_categories: string[];
  ai_provider: string;
  payment_provider: string;
}
