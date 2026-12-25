export class ApiError extends Error {
  constructor(public code: string, message: string, public status: number) { super(message); }
}

async function fail(r: Response): Promise<never> {
  const body = await r.json().catch(() => null);
  throw new ApiError(body?.error?.code ?? "NETWORK", body?.error?.message ?? "The server did not answer.", r.status);
}

const headers = (extra?: Record<string, string>) => ({ "Content-Type": "application/json", "X-Genie-Client": "web", ...extra });

export async function api<T>(path: string, method = "GET", body?: unknown, extra?: Record<string, string>): Promise<T> {
  const r = await fetch(`/api${path}`, { method, headers: headers(extra), body: body === undefined ? undefined : JSON.stringify(body) })
    .catch(() => { throw new ApiError("OFFLINE", "Can't reach the server. Check your connection and try again.", 0); });
  if (!r.ok) return fail(r);
  return r.status === 204 ? (undefined as T) : r.json();
}

/** Reads Server-Sent Events over fetch, which unlike EventSource supports POST and custom headers. */
export async function stream(path: string, onEvent: (event: string, data: any) => void,
  opts: { body?: unknown; signal?: AbortSignal; headers?: Record<string, string> } = {}): Promise<void> {
  const r = await fetch(`/api${path}`, { method: opts.body ? "POST" : "GET", headers: headers(opts.headers), signal: opts.signal,
    body: opts.body ? JSON.stringify(opts.body) : undefined })
    .catch((e) => { if (e.name === "AbortError") throw e; throw new ApiError("OFFLINE", "Can't reach the server. Check your connection and try again.", 0); });
  if (!r.ok || !r.body) return fail(r);
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const b of blocks) {
      const event = /^event: (.*)$/m.exec(b)?.[1], data = /^data: (.*)$/m.exec(b)?.[1];
      if (event && data) onEvent(event, JSON.parse(data));
    }
  }
}

export const inr = (n: number) => `₹${n.toLocaleString("en-IN")}`;
export const paise = (n: number) => `₹${(n / 100).toLocaleString("en-IN", { minimumFractionDigits: n % 100 ? 2 : 0, maximumFractionDigits: 2 })}`;
export const nice = (s: string) => s.replace(/_/g, " ").toLowerCase();
/** What the food is for, and what it should be like: the words the server uses, as people say them. */
export const OCCASION: Record<string, string> = { breakfast: "For breakfast", lunch: "For lunch", dinner: "For dinner", meal: "A full meal", snack: "As a snack" };
export const GOAL: Record<string, string> = { high_protein: "High protein", light: "Light", healthy: "Healthy", filling: "Filling" };
export const DIETS: Record<string, string> = { veg: "Vegetarian", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Non-vegetarian" };
export const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
export const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"];
export const CUISINES = ["South Indian", "North Indian", "Street Food", "Chinese", "Biryani", "Healthy", "Seafood", "Desserts"];
export const cuisineColor = (c: string) => `var(--c${Math.max(0, CUISINES.indexOf(c))})`;
