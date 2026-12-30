import { type FormEvent, useState } from "react";
import { type Answer, api, type Cell } from "./api";

const EXAMPLES = ["Total order amount by city", "How many orders were cancelled in Pune?", "Average unit price by category"];
const show = (v: Cell) => (v === null ? "empty" : typeof v === "number" ? v.toLocaleString("en-IN") : String(v));

export function Ask({ id, sample }: { id: string; sample: boolean }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function ask(text: string) {
    setQuestion(text);
    setBusy(true);
    setError("");
    setAnswer(null);
    try {
      setAnswer(await api.ask(id, text));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (question.trim().length > 2) void ask(question.trim());
  };

  return (
    <section>
      <h2>Ask the clean rows</h2>
      <p className="hint">Held rows are left out, and you can check the SQL behind every answer.</p>
      <form className="ask" onSubmit={submit}>
        <label className="sr" htmlFor="question">Your question</label>
        <input id="question" value={question} maxLength={300} placeholder="Type a question about this file" onChange={(e) => setQuestion(e.target.value)} />
        <button className="primary" disabled={busy || question.trim().length < 3}>{busy ? "Asking" : "Ask"}</button>
      </form>
      {sample && (
        <div className="examples">
          {EXAMPLES.map((q) => <button key={q} className="link" onClick={() => ask(q)} disabled={busy}>{q}</button>)}
        </div>
      )}
      <div aria-live="polite">
        {error && <p className="problem">{error}</p>}
        {answer && (
          <div className="answer">
            <p>{answer.explanation}</p>
            {answer.note && <p className="hint">{answer.note}</p>}
            {answer.rows.length === 1 && answer.columns.length === 1 ? (
              <p className="figure">{show(answer.rows[0][0])}</p>
            ) : answer.rows.length ? (
              <div className="scroll">
                <table>
                  <thead><tr>{answer.columns.map((c, i) => <th key={c} className={typeof answer.rows[0][i] === "number" ? "num" : ""}>{c}</th>)}</tr></thead>
                  <tbody>
                    {answer.rows.map((row, i) => (
                      <tr key={i}>{row.map((v, j) => <td key={j} className={typeof v === "number" ? "num" : ""}>{show(v)}</td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p>No rows match.</p>}
            {answer.cut_off && <p className="hint">Only the first 200 rows are shown.</p>}
            <details>
              <summary>SQL, written by {answer.mode === "model" ? "the AI model" : "the built-in parser"}</summary>
              <pre>{answer.sql}</pre>
            </details>
          </div>
        )}
      </div>
    </section>
  );
}
