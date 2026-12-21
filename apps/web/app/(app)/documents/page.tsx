"use client";

import { ChangeEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, Doc } from "@/lib/api";

const ACCEPT = ".txt,.md,.markdown,.html,.htm,.pdf";

export default function DocumentsPage() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const refresh = useCallback(() => api.listDocuments().then(setDocs).catch(() => {}), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Poll while anything is still ingesting.
  useEffect(() => {
    if (!docs.some((d) => d.status === "pending" || d.status === "processing")) return;
    const t = setTimeout(refresh, 1500);
    return () => clearTimeout(t);
  }, [docs, refresh]);

  async function onFiles(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? []);
    setUploading(true);
    setError(null);
    for (const f of files) {
      try {
        await api.uploadDocument(f);
      } catch (err) {
        setError(`${f.name}: ${err instanceof ApiError ? err.message : "upload failed"}`);
      }
    }
    setUploading(false);
    if (fileInput.current) fileInput.current.value = "";
    refresh();
  }

  async function remove(d: Doc) {
    if (!confirm(`Delete "${d.title}"? This removes it from search and chat.`)) return;
    try {
      await api.deleteDocument(d.id);
      refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "delete failed");
    }
  }

  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>Documents</h1>
        <input ref={fileInput} type="file" multiple accept={ACCEPT} hidden onChange={onFiles} />
        <button type="button" disabled={uploading} onClick={() => fileInput.current?.click()}>
          {uploading ? "Uploading…" : "Upload files"}
        </button>
      </div>
      {error && <div className="error">{error}</div>}
      <div className="panel">
        {docs.length === 0 ? (
          <p className="muted">No documents yet. Upload text, Markdown, HTML or PDF files.</p>
        ) : (
          <table>
            <thead>
              <tr><th>Title</th><th>Status</th><th>Chunks</th><th>Size</th><th>Added</th><th /></tr>
            </thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id}>
                  <td>{d.title}</td>
                  <td><span className={`badge ${d.status}`} title={d.error ?? ""}>{d.status}</span></td>
                  <td>{d.chunk_count}</td>
                  <td>{(d.size_bytes / 1024).toFixed(1)} KB</td>
                  <td>{new Date(d.created_at).toLocaleDateString()}</td>
                  <td><button className="secondary" onClick={() => remove(d)}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
