/** Finds the words of a message that produced each extracted constraint. Only constraints the server reported are looked up. */
export interface Evidence { key: string; from: number; to: number }
const SYNONYMS: Record<string, string> = { peanut: "peanuts?|ground ?nuts?|moong ?fall?i", tree_nut: "(?:tree )?nuts?|cashews?|almonds?|walnuts?|kaju|badam", dairy: "dairy|milk|lactose", gluten: "gluten|wheat", soy: "soya?|soybeans?", egg: "eggs?|anda", shellfish: "shell ?fish|prawns?|shrimps?" };

export function evidence(text: string, c: Record<string, any>): Evidence[] {
  const out: Evidence[] = [];
  const find = (key: string, re: RegExp) => { const m = re.exec(text); if (m && !out.some((e) => m.index < e.to && m.index + m[0].length > e.from)) out.push({ key, from: m.index, to: m.index + m[0].length }); };
  const num = (n: number) => String(n).replace(/\B(?=(\d{3})+$)/g, ",?");
  if (c.max_eta_minutes) find("time", new RegExp(`\\b${c.max_eta_minutes}\\s*-?\\s*(?:minutes?|mins?)\\b`, "i"));
  if (c.max_total) find("budget", new RegExp(`(?:₹|rs\\.?\\s*)?\\b${num(c.max_total)}\\b`, "i"));
  for (const a of c.exclude_allergens ?? []) find(`no-${a}`, new RegExp(`\\b(?:${SYNONYMS[a] ?? String(a).replace(/[^a-z ]/gi, ".?")})\\b`, "i"));
  if (c.diet) find("diet", { veg: /\b(?:pure )?veg(?:etarian|gie)?\b/i, jain: /\bjain\b/i, eggetarian: /\beggetarian\b/i, nonveg: /\bnon[- ]?veg(?:etarian)?\b/i }[c.diet as "veg"] ?? /$^/);
  if (c.min_spice !== undefined || c.max_spice !== undefined) find("spice", /\b(?:less |very |extra |kam |not )?(?:spic(?:y|ier)|spice|teekha|tikha|hot|mild(?:er)?)\b/i);
  if (c.cuisine) find("want", new RegExp(c.cuisine, "i")); else if (c.query) find("want", new RegExp(`${String(c.query).replace(/[^\w ]/g, ".")}s?`, "i"));
  return out.sort((a, b) => a.from - b.from);
}
