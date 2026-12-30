export type Rule = {
  column: string;
  kind: "not_null" | "unique" | "type" | "range" | "allowed_values" | "pattern";
  type: string | null;
  min: number | string | null;
  max: number | string | null;
  values: string[] | null;
  pattern: string | null;
  reason: string;
  source: "ai" | "profile" | "you";
  status: "suggested" | "approved" | "rejected";
  failing: number | null;
};
export type Run = {
  id: string;
  loaded: number;
  clean: number;
  held: number;
  by_rule: { rule: string; rows: number }[];
  map: { cells: number; held: [number, string[]][] };
};
export type Dataset = {
  id: string;
  name: string;
  profile: { rows: number; columns: { name: string; type: string }[] };
  rules: Rule[];
  run: Run | null;
};
export type Cell = string | number | boolean | null;
export type Answer = {
  mode: "model" | "parser";
  sql: string;
  explanation: string;
  note: string | null;
  columns: string[];
  rows: Cell[][];
  cut_off: boolean;
};
export type HeldRow = Record<string, Cell> & { _row: number; _failed: string[] };

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, init);
  } catch {
    throw new Error("The server did not respond. Check that it is running, then try again.");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : `The request failed (${res.status}).`);
  }
  return body as T;
}
const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => call<{ model: string | null }>("/health"),
  sample: () => call<Dataset>("/datasets/sample", { method: "POST" }),
  upload: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return call<Dataset>("/datasets", { method: "POST", body });
  },
  suggest: (id: string) => call<{ rules: Rule[]; note: string | null }>(`/datasets/${id}/suggest`, { method: "POST" }),
  saveRules: (id: string, rules: Rule[]) => call<{ rules: Rule[] }>(`/datasets/${id}/rules`, send("PUT", rules)),
  run: (id: string) => call<Run>(`/datasets/${id}/runs`, { method: "POST" }),
  held: (id: string, rule: string | null) =>
    call<HeldRow[]>(`/datasets/${id}/held${rule ? `?rule=${encodeURIComponent(rule)}` : ""}`),
  ask: (id: string, question: string) => call<Answer>(`/datasets/${id}/ask`, send("POST", { question })),
};

export const keyOf = (r: Rule) => `${r.column}:${r.kind}`;
export const count = (n: number) => n.toLocaleString("en-IN");

export function describe(r: Rule): string {
  switch (r.kind) {
    case "not_null": return "must have a value";
    case "unique": return "must not repeat";
    case "type": return { BIGINT: "must be a whole number", DOUBLE: "must be a number", DATE: "must be a date", TIMESTAMP: "must be a date and time" }[r.type ?? ""] ?? `must be ${r.type}`;
    case "allowed_values": return `must be one of ${r.values?.join(", ")}`;
    case "pattern": return /@/.test(r.pattern ?? "") ? "must look like an email address" : `must match ${r.pattern}`;
    case "range": {
      const max = r.max === "today" ? "today" : r.max;
      if (r.min !== null && r.max !== null) return `must be from ${r.min} to ${max}`;
      return r.min !== null ? `must be ${r.min} or more` : r.max === "today" ? "must not be after today" : `must be ${max} or less`;
    }
  }
}
