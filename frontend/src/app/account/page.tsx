"use client";
// Account: who you are signed in as (from POST /auth/session), and where your data lives.
import { KeyRound, LogOut, ShieldCheck, UserRound } from "lucide-react";
import { Card, LinkButton, PageHeader, PageLoading, SectionTitle, when, Button } from "@/components/ui";
import { useRequireAuth } from "@/lib/auth";

export default function AccountPage() {
  const { user, me, signOut } = useRequireAuth();
  if (!user || !me) return <PageLoading />;
  const rows: [string, string][] = [
    ["Name", me.display_name ?? user.displayName ?? "–"],
    ["Email", me.email ?? "–"],
    ["Signed in with", (me.provider ?? "–").replace(".com", "")],
    ["Member since", when(me.created_at)],
    ["Last sign-in", when(me.last_login_at)],
    ["Role", me.is_admin ? "Administrator" : "Member"],
  ];
  return (
    <div className="space-y-8">
      <PageHeader eyebrow="Settings" title="Account" intro="Sign-in is handled by Firebase. This app never sees your Google or GitHub password." />
      <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]">
        <Card>
          <div className="mb-5 flex items-center gap-4">
            <span className="grid h-14 w-14 place-items-center rounded-panel bg-lab-raised text-mist" aria-hidden>
              {user.photoURL ? <img src={user.photoURL} alt="" className="h-14 w-14 rounded-panel object-cover" referrerPolicy="no-referrer" /> : <UserRound size={26} />}
            </span>
            <div>
              <p className="font-display text-xl font-semibold">{rows[0][1]}</p>
              <p className="text-sm text-mist">{rows[1][1]}</p>
            </div>
            {me.is_admin && <span className="ml-auto inline-flex items-center gap-1 rounded-sm bg-amber px-2 py-1 font-mono text-[11px] font-semibold text-amber-ink"><ShieldCheck size={13} aria-hidden /> ADMIN</span>}
          </div>
          <dl className="divide-y divide-line border-t border-line">
            {rows.slice(2).map(([k, v]) => (
              <div key={k} className="grid grid-cols-[10rem_1fr] gap-4 py-3 text-sm">
                <dt className="text-faint">{k}</dt>
                <dd className="text-ink">{v}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <div className="space-y-6">
          <Card>
            <SectionTitle>API keys</SectionTitle>
            <p className="text-sm text-mist">Your LLM keys are encrypted on the server and only ever shown masked.</p>
            <LinkButton href="/keys" variant="secondary" className="mt-4"><KeyRound size={15} aria-hidden /> Manage keys</LinkButton>
          </Card>
          <Card>
            <SectionTitle>Session</SectionTitle>
            <p className="text-sm text-mist">Signing out ends this browser&apos;s session. Running evaluations keep going on the server.</p>
            <Button variant="secondary" className="mt-4" onClick={signOut}><LogOut size={15} aria-hidden /> Sign out</Button>
          </Card>
        </div>
      </div>
    </div>
  );
}
