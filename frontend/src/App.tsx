import { useEffect, useState } from "react";
import { api, count, type Dataset, describe, type HeldRow, keyOf, type Rule, type Run } from "./api";
import { Ask } from "./Ask";
import { RowMap } from "./RowMap";

export function App() {
  const [model, setModel] = useState<string | null>(null);
  const [data, setData] = useState<Dataset | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [stale, setStale] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const [held, setHeld] = useState<HeldRow[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => { api.health().then((h) => setModel(h.model)).catch((e) => setError(e.message)); }, []);
  useEffect(() => {
    if (!data || !run) return;
    let current = true;
    api.held(data.id, picked).then((r) => current && setHeld(r)).catch((e) => current && setError(e.message));
    return () => { current = false; };
  }, [data, run, picked]);

  async function during(what: string, work: () => Promise<void>) {
    setBusy(what);
    setError("");
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(""); }
  }

  const load = (get: () => Promise<Dataset>) => during("load", async () => {
    const d = await get();
    setData(d); setRules(d.rules); setRun(d.run); setPicked(null); setHeld([]); setNote(""); setStale(false);
    if (!d.rules.length) {
      const s = await api.suggest(d.id);
      setRules(s.rules);
      setNote(s.note ?? "");
    }
  });
  const decide = (keys: string[], status: Rule["status"]) => {
    setRules((all) => all.map((r) => (keys.includes(keyOf(r)) ? { ...r, status } : r)));
    if (run) setStale(true);
  };
  const check = () => during("run", async () => {
    await api.saveRules(data!.id, rules);
    const result = await api.run(data!.id);
    setPicked(null); setRun(result); setStale(false);
  });

  const approved = rules.filter((r) => r.status === "approved").length;
  const passing = rules.filter((r) => !r.failing);
  const open = rules.filter((r) => r.status === "suggested");

  return (
    <>
      <header>
        <strong>Data Quality Copilot</strong>
        <span className="hint">{model ? `Suggestions and answers use ${model}` : "Running without an AI model"}</span>
      </header>
      <main>
        {!data ? (
          <div className="start">
            <h1>Find the bad rows before your dashboard does</h1>
            <p>Load a CSV. You get suggested checks, you decide which ones apply, and only clean rows move on to be queried.</p>
            <div className="actions">
              <button className="primary" disabled={!!busy} onClick={() => load(api.sample)}>{busy ? "Loading" : "Load sample orders"}</button>
              <label className="file">
                <input type="file" accept=".csv,text/csv" disabled={!!busy} onChange={(e) => { const f = e.target.files?.[0]; if (f) void load(() => api.upload(f)); e.target.value = ""; }} />
                <span>Upload a CSV</span>
              </label>
            </div>
            <p className="hint">The sample has 3,000 made-up orders with 124 planted mistakes. Uploads can be up to 10 MB.</p>
          </div>
        ) : (
          <>
            <div className="title">
              <h1>{data.name}</h1>
              <button className="link" onClick={() => { setData(null); setRun(null); setError(""); }}>Load another file</button>
            </div>
            <p className="tally" aria-live="polite">
              {run ? (
                <><b className="pass">{count(run.clean)} clean</b> <b className="held">{count(run.held)} held back</b> <span>of {count(run.loaded)} rows</span></>
              ) : <span>{count(data.profile.rows)} rows, {data.profile.columns.length} columns, not checked yet</span>}
            </p>
            <RowMap rows={data.profile.rows} run={run} rule={picked} />
            <p className="hint">
              {data.profile.rows > 3000 ? `Each dot stands for about ${count(Math.round(data.profile.rows / 3000))} rows, in file order.` : "Each dot is one row, in file order."}
            </p>

            <section>
              <div className="title">
                <h2>Decide which rules apply</h2>
                {open.length > 0 && <button className="link" onClick={() => decide(open.map(keyOf), "approved")}>Approve the {open.length} left</button>}
              </div>
              {note && <p className="hint">{note}</p>}
              {busy === "load" ? <p>Studying the columns</p> : rules.length === 0 ? (
                <p>No rule stood out for this file. Try a file with more rows.</p>
              ) : (
                <>
                  <RuleList rules={rules.filter((r) => r.failing)} decide={decide} />
                  {passing.length > 0 && (
                    <details className="passing">
                      <summary>{passing.length} more rules that every row already passes</summary>
                      <p className="hint">They find nothing today, but would catch a mistake if the rules are used on a new file.</p>
                      <RuleList rules={passing} decide={decide} />
                    </details>
                  )}
                </>
              )}
              <div className="actions">
                <button className="primary" disabled={!approved || !!busy} onClick={check}>
                  {busy === "run" ? "Checking" : approved ? `Check rows with ${approved} ${approved === 1 ? "rule" : "rules"}` : "Approve a rule to start"}
                </button>
                {stale && <span className="hint">You changed the rules. Check again to update the results.</span>}
              </div>
            </section>

            {run && run.held > 0 && (
              <section>
                <h2>Held rows</h2>
                <div className="filters" role="group" aria-label="Filter held rows by rule">
                  <button aria-pressed={!picked} onClick={() => setPicked(null)}>All {count(run.held)}</button>
                  {run.by_rule.map((b) => (
                    <button key={b.rule} aria-pressed={picked === b.rule} onClick={() => setPicked(b.rule)}>{ruleName(b.rule)} {count(b.rows)}</button>
                  ))}
                </div>
                <div className="scroll tall">
                  <table>
                    <thead><tr><th>Row</th>{data.profile.columns.map((c) => <th key={c.name}>{c.name}</th>)}</tr></thead>
                    <tbody>
                      {held.map((row) => {
                        const bad = new Set(row._failed.map((f) => f.split(":")[0]));
                        return (
                          <tr key={row._row}>
                            <td className="num">{row._row}</td>
                            {data.profile.columns.map((c) => <td key={c.name} className={bad.has(c.name) ? "bad" : ""}>{row[c.name] ?? "empty"}</td>)}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {(picked ? run.by_rule.find((b) => b.rule === picked)?.rows ?? 0 : run.held) > 50 && <p className="hint">Showing the first 50.</p>}
              </section>
            )}
            {run && <Ask id={data.id} sample={data.name === "orders.csv"} />}
          </>
        )}
        {error && <p className="problem" role="alert">{error}</p>}
      </main>
    </>
  );
}

function RuleList({ rules, decide }: { rules: Rule[]; decide: (keys: string[], status: Rule["status"]) => void }) {
  return (
    <ul className="rules">
      {rules.map((r) => (
        <li key={keyOf(r)} className={r.status}>
          <div>
            <p><b>{r.column}</b> {describe(r)}</p>
            <p className="hint">{r.reason}{r.source === "ai" && " Suggested by the AI model."}</p>
          </div>
          <span className={r.failing ? "fails held" : "fails"}>{r.failing ? `${count(r.failing)} fail` : "all pass"}</span>
          <div className="choice" role="group" aria-label={`${r.column} ${describe(r)}`}>
            <button aria-pressed={r.status === "approved"} onClick={() => decide([keyOf(r)], "approved")}>Approve</button>
            <button aria-pressed={r.status === "rejected"} onClick={() => decide([keyOf(r)], "rejected")}>Reject</button>
          </div>
        </li>
      ))}
    </ul>
  );
}

function ruleName(key: string): string {
  const [column, kind] = key.split(":");
  const what: Record<string, string> = { not_null: "is empty", unique: "repeats", type: "has the wrong type", range: "is out of range", allowed_values: "is not on the list", pattern: "has the wrong format" };
  return `${column} ${what[kind]}`;
}
