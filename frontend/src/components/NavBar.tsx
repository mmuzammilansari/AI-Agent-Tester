"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/lib/auth";

const LINKS = [
  { href: "/dashboard", label: "My tests" },
  { href: "/runs/new", label: "New test" },
  { href: "/keys", label: "API keys" },
];

export function NavBar() {
  const { user, me, signOut } = useAuth();
  const links = me?.is_admin ? [...LINKS, { href: "/admin", label: "Admin" }] : LINKS;
  const path = usePathname();
  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-6xl items-center gap-6 px-4 py-3">
        <Link href="/" className="flex items-center gap-2 font-semibold text-slate-900">
          <span className="grid h-7 w-7 place-items-center rounded-lg bg-indigo-600 text-sm text-white">AT</span>
          Agent Tester
        </Link>
        {user && (
          <nav className="flex gap-1 text-sm">
            {links.map((l) => (
              <Link
                key={l.href}
                href={l.href}
                className={`rounded-md px-3 py-1.5 ${path === l.href || (l.href === "/admin" && path.startsWith("/admin")) ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-600 hover:bg-slate-100"}`}
              >
                {l.label}
              </Link>
            ))}
          </nav>
        )}
        {!user && (
          <div className="ml-auto flex items-center gap-2 text-sm">
            <a href="/#how" className="hidden rounded-md px-3 py-1.5 text-slate-600 hover:bg-slate-100 sm:inline">How it works</a>
            {path !== "/login" && (
              <Link href="/login" className="rounded-lg bg-indigo-600 px-4 py-1.5 font-medium text-white hover:bg-indigo-700">
                Sign in
              </Link>
            )}
          </div>
        )}
        {user && (
          <div className="ml-auto flex items-center gap-3 text-sm">
            <span className="hidden text-slate-500 sm:inline">{user.email || user.displayName}</span>
            <button onClick={signOut} className="rounded-md px-3 py-1.5 text-slate-600 hover:bg-slate-100">
              Sign out
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
