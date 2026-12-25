export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";
export interface Me { name: string; kind: string; diet: Diet; allergens: string[]; budget_inr: number | null; city: string; address: string; coords_source: string }
export interface ProfileIn { diet: Diet; allergens: string[]; city: string; budget: number | null }
export interface Dish {
  dish_id: string; name: string; restaurant_id: string; restaurant_name: string; cuisine: string; price_inr: number;
  veg_type: "veg" | "egg" | "nonveg"; jain_friendly: boolean; spice_level: number; allergens: string[]; rating: number;
  restaurant_rating: number; prep_minutes: number; eta_minutes: number | null; compatible: boolean; blocked_reasons: string[];
}
/** A dish in "more matches". `tag` is an estimate from the kind of dish, never a measurement. */
export interface Match extends Omit<Dish, "compatible" | "blocked_reasons"> { score: number; tag: string | null }
export interface Matches { items: Match[]; total: number }
export interface CartItem extends Dish { quantity: number; line_total_inr: number }
export interface Cart {
  cart_id: string | null; version: number; items: CartItem[]; item_count: number; total_inr: number;
  restaurant_id: string | null; restaurant_name: string | null; eta_minutes: number | null; budget_inr: number | null;
  remaining_budget_inr: number | null; limits: Limits; is_valid: boolean; problems: { code: string; message: string }[]; warnings: string[];
}
export interface Limits { max_total?: number; max_eta_minutes?: number; exclude_allergens?: string[]; diet?: Diet }
export interface Meal {
  items: (Dish & { quantity: number })[]; restaurant_id: string; restaurant_name: string; cuisine: string; total_inr: number;
  eta_minutes: number; rating: number; score: number; score_breakdown: Record<string, number>; pareto?: boolean;
}
export type UniverseName = "VELOCITY" | "EQUILIBRIUM" | "INDULGENCE" | "VALUE";
export interface Universe extends Meal {
  universes: UniverseName[]; option: number; proven_optimal: boolean; saves_inr: number;
  versus_equilibrium: { price_inr: number; eta_minutes: number; rating: number };
}
export interface Suggestion { label: string; relaxes: string[]; changes: Record<string, unknown>; example?: Meal; keep_cart?: boolean }
export interface Check { check: string; label: string; status: "pass" | "fail" | "unknown" | "attention"; code: string; detail: string }
export interface Passport { checks: Check[]; cart_version: number; cart_hash: string; passport_hash: string; total_inr: number; eta_minutes: number; validated_at: string; disclaimer: string }
export interface Line { dish_id: string; name: string; quantity: number; unit_price_inr: number; line_total_inr: number }
export interface Confirmation {
  stage: 1 | 2; total_inr: number; eta_minutes?: number; items: Line[]; restaurant_name?: string; expires_at: string;
  reasons: { code: string; message: string }[]; delivery_address?: { line: string; city: string }; warnings?: string[]; passport: Passport | null;
}
export type Status = "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";
export interface Order {
  order_id: string; status: Status; restaurant_name: string; total_inr: number; eta_minutes: number; placed_at: string; items: Line[];
  delivery_address: { line: string; city: string }; timeline: { status: Status; at: string }[]; expected: Partial<Record<Status, string>>; can_cancel: boolean;
}
export interface ToolEvent { id: number; name: string; args: Record<string, unknown>; status: "running" | "ok" | "blocked" | "error"; summary?: string; ms?: number; code?: string }
export interface TraceEvent { step: string; detail: string; data: Record<string, unknown> }
export interface UiComponent { name: string; props: Record<string, unknown> }
export interface Message {
  id: string; role: "user" | "genie"; text: string[]; components: UiComponent[]; tools: ToolEvent[]; trace: TraceEvent[];
  done?: { latency_ms: number; tool_calls: number; understanding?: string; input_tokens?: number; output_tokens?: number; cost_usd?: number };
}
export interface Action { type: "approve" | "accept" | "choose" | "add" | "checkout" | "track" | "cancel"; index?: number; dish_id?: string; replace?: boolean; order_id?: string; passport_hash?: string }
