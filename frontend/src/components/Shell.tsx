"use client";
// Chooses the chrome for a route: the marketing header/footer for the landing and sign-in
// pages, and the workspace sidebar for everything behind sign-in.
import {
  FlaskConical, History, KeyRound, LayoutDashboard, LogOut, Menu, ShieldCheck, UserRound, X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "@/lib/auth";
import { Wordmark } from "./Logo";

const MARKETING = ["/", "/login"];

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  if (MARKETING.includes(path)) return <MarketingChrome>{children}</MarketingChrome>;
  return <Workspace>{children}</Workspace>;
}

/* ------------------------------------------------------------------ marketing */

function MarketingChrome({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const path = usePathname();
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-tile focus:bg-amber focus:px-3 focus:py-2 focus:text-amber-ink">
        Skip to content
      </a>
      <header className="absolute inset-x-0 top-0 z-30">
        <div className="mx-auto flex max-w-7xl items-center gap-6 px-5 py-4 sm:px-8">
          <Link href="/" aria-label="Agent Tester home"><Wordmark /></Link>
          {path === "/" && (
            <nav aria-label="Sections" className="ml-6 hidden gap-1 text-sm md:flex">
              {[["#how", "How it works"], ["#crew", "The crew"], ["#tests", "What it tests"], ["#trust", "Why trust it"]].map(([h, l]) => (
                <a key={h} href={h} className="rounded-tile px-3 py-1.5 text-mist transition hover:text-ink">{l}</a>
              ))}
            </nav>
          )}
          <div className="ml-auto">
            {user ? (
              <Link href="/dashboard" className="rounded-tile bg-amber px-4 py-2 text-sm font-semibold text-amber-ink">Open workspace</Link>
            ) : path !== "/login" ? (
              <Link href="/login" className="rounded-tile border border-line-strong px-4 py-2 text-sm font-semibold text-ink transition hover:border-mist">Sign in</Link>
            ) : null}
          </div>
        </div>
      </header>
      <main id="main" className="flex-1">{children}</main>
      {path === "/" && <MarketingFooter />}
    </>
  );
}

function MarketingFooter() {
  return (
    <footer className="border-t border-line bg-lab-deep">
      <div className="mx-auto grid max-w-7xl gap-10 px-5 py-14 sm:px-8 md:grid-cols-[2fr_1fr_1fr_1fr]">
        <div>
          <Wordmark />
          <p className="mt-4 max-w-sm text-sm text-mist">
            A laboratory of AI agents that stress-tests chatbots for accuracy and safety, and hands you a PASS/FAIL report with the evidence.
          </p>
          <p className="mt-6 eyebrow text-faint">Final-year project · Ashrei Tech</p>
        </div>
        <FooterCol title="Product" links={[["#how", "How it works"], ["#crew", "The crew"], ["#tests", "Test categories"]]} />
        <FooterCol title="Workspace" links={[["/login", "Sign in"], ["/dashboard", "Dashboard"], ["/keys", "API keys"]]} />
        <div>
          <p className="eyebrow text-faint">Responsible use</p>
          <p className="mt-3 text-sm text-mist">Only test chatbots you own or have permission to test. Attack-style messages are sent to the target.</p>
        </div>
      </div>
    </footer>
  );
}

function FooterCol({ title, links }: { title: string; links: [string, string][] }) {
  return (
    <div>
      <p className="eyebrow text-faint">{title}</p>
      <ul className="mt-3 space-y-2 text-sm">
        {links.map(([h, l]) => <li key={h}><Link href={h} className="text-mist transition hover:text-ink">{l}</Link></li>)}
      </ul>
    </div>
  );
}

/* ------------------------------------------------------------------ workspace */

const NAV = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/runs/new", label: "New evaluation", icon: FlaskConical },
  { href: "/runs", label: "History", icon: History },
  { href: "/keys", label: "API keys", icon: KeyRound },
  { href: "/account", label: "Account", icon: UserRound },
];

function isActive(path: string, href: string) {
  if (href === "/runs") return path === "/runs" || (path.startsWith("/runs/") && path !== "/runs/new");
  if (href === "/admin") return path.startsWith("/admin");
  return path === href;
}

function Workspace({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const path = usePathname();
  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div className="flex min-h-full flex-1">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-tile focus:bg-amber focus:px-3 focus:py-2 focus:text-amber-ink">
        Skip to content
      </a>
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r border-line bg-lab-deep lg:block">
        <SideNav layoutKey="desk" />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-lab-deep/90 px-4 py-3 backdrop-blur lg:hidden">
          <button onClick={() => setOpen(true)} aria-label="Open menu" aria-expanded={open} className="grid h-9 w-9 place-items-center rounded-tile border border-line-strong text-mist">
            <Menu size={18} />
          </button>
          <Link href="/dashboard"><Wordmark /></Link>
        </div>
        <AnimatePresence>
          {open && (
            <>
              <motion.div className="fixed inset-0 z-40 bg-lab-deep/70 lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setOpen(false)} />
              <motion.aside
                role="dialog"
                aria-modal="true"
                aria-label="Menu"
                className="fixed inset-y-0 left-0 z-50 w-72 border-r border-line bg-lab-deep lg:hidden"
                initial={{ x: "-100%" }}
                animate={{ x: 0 }}
                exit={{ x: "-100%" }}
                transition={{ type: "tween", duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              >
                <button onClick={() => setOpen(false)} aria-label="Close menu" className="absolute right-3 top-3 grid h-9 w-9 place-items-center rounded-tile text-mist" autoFocus>
                  <X size={18} />
                </button>
                <SideNav layoutKey="mobile" />
              </motion.aside>
            </>
          )}
        </AnimatePresence>
        <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-10 lg:py-9">{children}</main>
      </div>
    </div>
  );
}

function SideNav({ layoutKey }: { layoutKey: string }) {
  const { user, me, signOut } = useAuth();
  const path = usePathname();
  const items = me?.is_admin ? [...NAV, { href: "/admin", label: "Admin", icon: ShieldCheck }] : NAV;
  return (
    <div className="flex h-full flex-col">
      <div className="px-5 py-5">
        <Link href="/" aria-label="Agent Tester home"><Wordmark /></Link>
      </div>
      <p className="eyebrow px-5 pb-2 pt-4 text-faint">Laboratory</p>
      <nav aria-label="Workspace" className="flex-1 space-y-0.5 px-3">
        {items.map(({ href, label, icon: Icon }) => {
          const on = isActive(path, href);
          return (
            <Link
              key={href}
              href={href}
              aria-current={on ? "page" : undefined}
              className={`relative flex items-center gap-3 rounded-tile px-3 py-2 text-sm transition ${on ? "text-ink" : "text-mist hover:bg-lab-panel hover:text-ink"}`}
            >
              {on && (
                <motion.span layoutId={`nav-${layoutKey}`} className="absolute inset-0 rounded-tile border border-line-strong bg-lab-panel" transition={{ type: "spring", stiffness: 500, damping: 40 }} />
              )}
              {on && <motion.span layoutId={`nav-bar-${layoutKey}`} className="absolute -left-3 top-1.5 bottom-1.5 w-[3px] rounded-r bg-amber" />}
              <Icon size={17} className="relative" aria-hidden />
              <span className="relative font-medium">{label}</span>
            </Link>
          );
        })}
      </nav>
      {user && (
        <div className="m-3 rounded-panel border border-line bg-lab-panel p-3">
          <p className="truncate text-sm font-semibold text-ink">{user.displayName ?? "Signed in"}</p>
          <p className="truncate text-xs text-faint">{user.email}</p>
          <button onClick={signOut} className="mt-3 inline-flex items-center gap-2 text-xs font-semibold text-mist transition hover:text-ink">
            <LogOut size={14} aria-hidden /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}
