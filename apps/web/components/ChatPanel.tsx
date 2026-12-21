"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { api, ask, ChatMessage, Citation, citationLocation, Conversation } from "@/lib/api";

type Draft = { content: string; citations: Citation[] };

export function ChatPanel() {
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  // Set when send() creates the conversation, so loading its (empty) history
  // doesn't wipe the message being sent.
  const skipLoad = useRef<string | null>(null);

  useEffect(() => {
    api.listConversations().then((cs) => {
      setConvs(cs);
      if (cs[0]) setActive(cs[0].id);
    });
    return () => abort.current?.abort();
  }, []);

  useEffect(() => {
    if (active && skipLoad.current === active) return;
    if (active) api.listMessages(active).then(setMessages);
    else setMessages([]);
  }, [active]);

  useEffect(() => {
    // Block body: scrollIntoView may return a Promise, which must not become the cleanup.
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, draft]);

  async function newConversation(keepMessages = false) {
    const c = await api.createConversation();
    skipLoad.current = keepMessages ? c.id : null;
    setConvs((cs) => [c, ...cs]);
    setActive(c.id);
    return c.id;
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    const question = input.trim();
    if (!question || draft) return;
    setError(null);
    setInput("");
    const convId = active ?? (await newConversation(true));
    const optimistic: ChatMessage = {
      id: `local-${Date.now()}`, role: "user", content: question, citations: [],
      created_at: new Date().toISOString(),
    };
    setMessages((m) => [...m, optimistic]);
    setDraft({ content: "", citations: [] });
    abort.current = new AbortController();

    let answer: Draft = { content: "", citations: [] };
    await ask(convId, question, {
      onCitations: (citations) => { answer = { ...answer, citations }; setDraft(answer); },
      onDelta: (t) => { answer = { ...answer, content: answer.content + t }; setDraft(answer); },
      onDone: (id) => setMessages((m) => [...m, {
        id, role: "assistant", content: answer.content, citations: answer.citations,
        created_at: new Date().toISOString(),
      }]),
      onError: setError,
    }, abort.current.signal).catch((err) => {
      if ((err as Error).name !== "AbortError") setError("Connection lost");
    });
    setDraft(null);
    api.listConversations().then(setConvs);
  }

  return (
    <div className="chat">
      <div className="convs">
        <button onClick={() => newConversation()}>New chat</button>
        {convs.map((c) => (
          <button key={c.id} className={c.id === active ? "" : "secondary"}
            onClick={() => setActive(c.id)} title={c.title}>
            {c.title}
          </button>
        ))}
      </div>
      <div className="thread">
        <div className="messages">
          {messages.length === 0 && !draft && (
            <p className="muted">Ask anything about your organization&apos;s documents.</p>
          )}
          {messages.map((m) => <Bubble key={m.id} role={m.role} content={m.content} citations={m.citations} />)}
          {draft && <Bubble role="assistant" content={draft.content || "…"} citations={draft.citations} />}
          <div ref={bottom} />
        </div>
        {error && <div className="error">{error}</div>}
        <form className="composer" onSubmit={send}>
          <input type="text" value={input} onChange={(e) => setInput(e.target.value)}
            placeholder="Ask a question…" aria-label="Question" />
          <button disabled={!input.trim() || !!draft}>Send</button>
          {draft && (
            <button type="button" className="secondary" onClick={() => abort.current?.abort()}>Stop</button>
          )}
        </form>
      </div>
    </div>
  );
}

function Bubble({ role, content, citations }: { role: string; content: string; citations: Citation[] }) {
  // Only show sources the answer actually cites, e.g. "[2]".
  const used = role === "assistant"
    ? citations.filter((c) => content.includes(`[${c.index}]`))
    : [];
  return (
    <div className={`msg ${role}`}>
      {content}
      {used.length > 0 && (
        <div className="cites">
          {used.map((c) => (
            <span key={c.chunk_id} className="cite" title={c.snippet}>
              [{c.index}] {c.title}{citationLocation(c) && `, ${citationLocation(c)}`}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
