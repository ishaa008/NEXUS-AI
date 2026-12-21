"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError, session } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [orgName, setOrgName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { access_token } =
        mode === "login"
          ? await api.login(email, password)
          : await api.register(email, password, orgName || "My workspace");
      session.set(access_token);
      const me = await api.me();
      if (me.orgs[0]) session.setOrg(me.orgs[0].id);
      router.replace("/chat");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth panel">
      <form className="stack" onSubmit={submit}>
        <h1>{mode === "login" ? "Sign in to Nexus" : "Create your workspace"}</h1>
        <input type="email" placeholder="Email" value={email} required
          onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        <input type="password" placeholder="Password (8+ characters)" value={password} required
          minLength={8} onChange={(e) => setPassword(e.target.value)}
          autoComplete={mode === "login" ? "current-password" : "new-password"} />
        {mode === "register" && (
          <input type="text" placeholder="Workspace name" value={orgName}
            onChange={(e) => setOrgName(e.target.value)} />
        )}
        {error && <div className="error">{error}</div>}
        <button disabled={busy}>{mode === "login" ? "Sign in" : "Create account"}</button>
        <button type="button" className="secondary"
          onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "New here? Create an account" : "Have an account? Sign in"}
        </button>
      </form>
    </div>
  );
}
