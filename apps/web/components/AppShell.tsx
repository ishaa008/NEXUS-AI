"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, Me, session } from "@/lib/api";

const LINKS = [
  { href: "/chat", label: "Chat" },
  { href: "/search", label: "Search" },
  { href: "/documents", label: "Documents" },
  { href: "/agents", label: "Research agent" },
];

/** Authenticated layout: redirects to /login without a session, renders nav + org switcher. */
export function AppShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [me, setMe] = useState<Me | null>(null);
  const [orgId, setOrgId] = useState<string | null>(null);

  useEffect(() => {
    if (!session.token) {
      router.replace("/login");
      return;
    }
    api
      .me()
      .then((m) => {
        setMe(m);
        const current = session.orgId && m.orgs.some((o) => o.id === session.orgId)
          ? session.orgId
          : m.orgs[0]?.id;
        if (current) {
          session.setOrg(current);
          setOrgId(current);
        }
      })
      .catch(() => router.replace("/login"));
  }, [router]);

  if (!me || !orgId) return null;

  return (
    <div className="shell">
      <nav className="nav">
        <div className="brand">Nexus AI</div>
        {LINKS.map((l) => (
          <Link key={l.href} href={l.href} className={pathname === l.href ? "active" : ""}>
            {l.label}
          </Link>
        ))}
        <div className="spacer" />
        {me.orgs.length > 1 && (
          <select
            aria-label="Organization"
            value={orgId}
            onChange={(e) => {
              session.setOrg(e.target.value);
              window.location.reload();
            }}
          >
            {me.orgs.map((o) => (
              <option key={o.id} value={o.id}>{o.name}</option>
            ))}
          </select>
        )}
        <div className="muted">{me.email}</div>
        <button className="secondary" onClick={() => { session.clear(); router.replace("/login"); }}>
          Sign out
        </button>
      </nav>
      <main key={orgId}>{children}</main>
    </div>
  );
}
