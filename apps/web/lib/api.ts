import { readSse } from "./sse";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Org = { id: string; name: string; role: string };
export type Me = { id: string; email: string; orgs: Org[] };
export type Doc = {
  id: string;
  title: string;
  mime_type: string;
  size_bytes: number;
  status: "pending" | "processing" | "ready" | "failed";
  error: string | null;
  chunk_count: number;
  created_at: string;
};
export type Citation = {
  index: number;
  document_id: string;
  title: string;
  chunk_id: string;
  /** 0-based chunk position in the document; absent on messages saved before it existed. */
  chunk?: number;
  /** 1-based PDF page; null for formats without pages. */
  page?: number | null;
  snippet: string;
};

/** Where a citation points inside its document, e.g. "p. 2" or "chunk 5". */
export function citationLocation(c: Pick<Citation, "page" | "chunk">): string {
  if (c.page != null) return `p. ${c.page}`;
  if (c.chunk != null) return `chunk ${c.chunk + 1}`;
  return "";
}
export type Conversation = { id: string; title: string; created_at: string };
export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  created_at: string;
};
export type SearchHit = {
  chunk_id: string;
  document_id: string;
  title: string;
  ordinal: number;
  text: string;
  score: number;
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

// Session storage: a token in localStorage is simple but readable by any script on the page.
// For production, move to an httpOnly cookie set by a Next.js route handler (docs/SECURITY.md).
const TOKEN_KEY = "nexus.token";
const ORG_KEY = "nexus.org";

export const session = {
  get token() {
    return typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY);
  },
  get orgId() {
    return typeof window === "undefined" ? null : localStorage.getItem(ORG_KEY);
  },
  set(token: string) {
    localStorage.setItem(TOKEN_KEY, token);
  },
  setOrg(orgId: string) {
    localStorage.setItem(ORG_KEY, orgId);
  },
  clear() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(ORG_KEY);
  },
};

function headers(extra?: HeadersInit): Headers {
  const h = new Headers(extra);
  if (session.token) h.set("Authorization", `Bearer ${session.token}`);
  if (session.orgId) h.set("X-Org-Id", session.orgId);
  return h;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_URL}/api/v1${path}`, { ...init, headers: headers(init.headers) });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const err = body?.error ?? { code: "http_error", message: body?.detail ?? res.statusText };
    if (res.status === 401) session.clear();
    throw new ApiError(res.status, err.code, typeof err.message === "string" ? err.message : "Request failed");
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  body: JSON.stringify(body),
  headers: { "Content-Type": "application/json" },
});

export const api = {
  register: (email: string, password: string, org_name: string) =>
    request<{ access_token: string }>("/auth/register", json({ email, password, org_name })),
  login: (email: string, password: string) =>
    request<{ access_token: string }>("/auth/login", json({ email, password })),
  me: () => request<Me>("/auth/me"),

  listDocuments: () => request<Doc[]>("/documents"),
  uploadDocument: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Doc>("/documents", { method: "POST", body: form });
  },
  deleteDocument: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),

  search: (q: string, k = 10) =>
    request<SearchHit[]>(`/search?${new URLSearchParams({ q, k: String(k) })}`),

  listConversations: () => request<Conversation[]>("/chat/conversations"),
  createConversation: () => request<Conversation>("/chat/conversations", { method: "POST" }),
  listMessages: (id: string) => request<ChatMessage[]>(`/chat/conversations/${id}/messages`),

  research: (task: string) =>
    request<{ output: string; steps: { tool: string; input: unknown }[]; stop_reason: string }>(
      "/agents/research",
      json({ task }),
    ),
};

export type AskHandlers = {
  onCitations?: (c: Citation[]) => void;
  onDelta?: (text: string) => void;
  onDone?: (messageId: string) => void;
  onError?: (message: string) => void;
};

/** Ask a question in a conversation and stream the answer. */
export async function ask(conversationId: string, content: string, h: AskHandlers, signal?: AbortSignal) {
  const res = await fetch(`${API_URL}/api/v1/chat/conversations/${conversationId}/messages`, {
    method: "POST",
    body: JSON.stringify({ content }),
    headers: headers({ "Content-Type": "application/json", Accept: "text/event-stream" }),
    signal,
  });
  if (!res.ok || !res.body) {
    const body = await res.json().catch(() => null);
    h.onError?.(body?.error?.message ?? `Request failed (${res.status})`);
    return;
  }
  for await (const ev of readSse(res.body)) {
    const data = ev.data as Record<string, unknown>;
    if (ev.event === "citations") h.onCitations?.(ev.data as Citation[]);
    else if (ev.event === "delta") h.onDelta?.(String(data.text ?? ""));
    else if (ev.event === "done") h.onDone?.(String(data.message_id ?? ""));
    else if (ev.event === "error") h.onError?.(String(data.message ?? "Error"));
  }
}
