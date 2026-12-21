"use client";

import { FormEvent, useState } from "react";
import { api, ApiError, SearchHit } from "@/lib/api";

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(e: FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    setError(null);
    try {
      setHits(await api.search(q.trim()));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Search failed");
    }
  }

  return (
    <div className="stack">
      <h1>Search</h1>
      <form className="row" onSubmit={run}>
        <input type="text" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Keywords or a question" aria-label="Search query" />
        <button>Search</button>
      </form>
      {error && <div className="error">{error}</div>}
      {hits && (
        <div className="panel">
          {hits.length === 0 && <p className="muted">No matches.</p>}
          {hits.map((h) => (
            <div key={h.chunk_id} className="hit">
              <strong>{h.title}</strong> <span className="muted">· chunk {h.ordinal}</span>
              <p>{h.text.length > 400 ? `${h.text.slice(0, 400)}…` : h.text}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
