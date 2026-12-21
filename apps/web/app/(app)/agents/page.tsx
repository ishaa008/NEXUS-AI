"use client";

import { FormEvent, useState } from "react";
import { api, ApiError } from "@/lib/api";

type Result = Awaited<ReturnType<typeof api.research>>;

export default function AgentsPage() {
  const [task, setTask] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api.research(task));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Agent run failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <h1>Research agent</h1>
      <p className="muted">
        Give the agent a task. It searches and reads your documents, then writes a cited report.
      </p>
      <form className="stack" onSubmit={run}>
        <textarea rows={4} value={task} onChange={(e) => setTask(e.target.value)}
          placeholder="e.g. Summarize every policy that mentions remote work and note any conflicts." />
        <div><button disabled={busy || !task.trim()}>{busy ? "Working…" : "Run"}</button></div>
      </form>
      {error && <div className="error">{error}</div>}
      {result && (
        <div className="panel stack">
          <div className="msg">{result.output}</div>
          <details>
            <summary className="muted">{result.steps.length} tool calls · {result.stop_reason}</summary>
            <ol>
              {result.steps.map((s, i) => (
                <li key={i} className="muted"><code>{s.tool}</code> {JSON.stringify(s.input)}</li>
              ))}
            </ol>
          </details>
        </div>
      )}
    </div>
  );
}
