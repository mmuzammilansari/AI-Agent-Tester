"use client";
// Shared building blocks: one look for every page. Status always carries an icon and a
// word, never colour alone.
import {
  AlertTriangle, Ban, CheckCircle2, CircleDashed, CircleHelp, Clock3, Info, Loader2, OctagonX, XCircle,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import {
  createContext, useCallback, useContext, useEffect, useRef, useState,
  type ButtonHTMLAttributes, type ReactNode,
} from "react";
import type { RunStatus, Severity, Status } from "@/lib/types";

/* ------------------------------------------------------------------ surfaces */

export function Card({ children, className = "", as: Tag = "div", flush = false }: { children: ReactNode; className?: string; as?: "div" | "section" | "article"; flush?: boolean }) {
  return <Tag className={`plate rounded-panel ${flush ? "" : "p-5"} ${className}`}>{children}</Tag>;
}

export function PageHeader({
  eyebrow, title, intro, actions,
}: { eyebrow?: string; title: ReactNode; intro?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
      <div className="min-w-0">
        {eyebrow && <p className="eyebrow text-faint">{eyebrow}</p>}
        <h1 className="mt-1 font-display text-2xl font-semibold tracking-tight text-ink sm:text-3xl">{title}</h1>
        {intro && <p className="mt-1.5 max-w-2xl text-sm text-mist">{intro}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function SectionTitle({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mb-3 flex items-baseline justify-between gap-3">
      <h2 className="font-display text-base font-semibold text-ink">{children}</h2>
      {aside && <div className="text-xs text-faint">{aside}</div>}
    </div>
  );
}

export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="lab-grid flex flex-col items-center rounded-panel border border-dashed border-line-strong px-6 py-12 text-center">
      {icon && <div className="mb-3 text-faint" aria-hidden>{icon}</div>}
      <p className="font-display text-lg font-semibold text-ink">{title}</p>
      {children && <div className="mt-1.5 max-w-md text-sm text-mist">{children}</div>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function StatTile({ label, value, sub, accent = false }: { label: string; value: ReactNode; sub?: ReactNode; accent?: boolean }) {
  return (
    <div className={`rounded-panel border p-4 ${accent ? "border-amber/40 bg-lab-raised" : "border-line bg-lab-panel"}`}>
      <p className="eyebrow text-faint">{label}</p>
      <p className="mt-2 font-display text-3xl font-semibold tabular-nums text-ink">{value}</p>
      {sub && <p className="mt-1 text-xs text-mist">{sub}</p>}
    </div>
  );
}

/* ------------------------------------------------------------------ actions */

type Variant = "primary" | "secondary" | "danger" | "ghost";
const VARIANT: Record<Variant, string> = {
  primary: "bg-amber text-amber-ink hover:brightness-105 disabled:opacity-45",
  secondary: "border border-line-strong bg-lab-panel text-ink hover:border-mist/60 hover:bg-lab-raised disabled:opacity-45",
  danger: "border border-danger/50 text-danger-text hover:bg-danger hover:text-lab-deep disabled:opacity-45",
  ghost: "text-mist hover:bg-lab-raised hover:text-ink disabled:opacity-45",
};
const BTN = "inline-flex items-center justify-center gap-2 rounded-tile px-4 py-2 text-sm font-semibold transition-[background,color,filter,transform] duration-150 active:scale-[0.98] disabled:cursor-not-allowed disabled:active:scale-100";

export function Button({ variant = "primary", className = "", ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return <button className={`${BTN} ${VARIANT[variant]} ${className}`} {...props} />;
}

export function LinkButton({ href, children, variant = "primary", className = "" }: { href: string; children: ReactNode; variant?: Variant; className?: string }) {
  return <Link href={href} className={`${BTN} ${VARIANT[variant]} ${className}`}>{children}</Link>;
}

/* ------------------------------------------------------------------ feedback */

const ALERT: Record<string, { cls: string; icon: ReactNode }> = {
  error: { cls: "border-danger/50 bg-danger/10 text-danger-text", icon: <OctagonX size={16} /> },
  info: { cls: "border-line-strong bg-lab-raised text-mist", icon: <Info size={16} /> },
  success: { cls: "border-mist/40 bg-mist/10 text-mist", icon: <CheckCircle2 size={16} /> },
  warning: { cls: "border-amber/45 bg-amber/10 text-amber", icon: <AlertTriangle size={16} /> },
};

export function Alert({ kind = "error", children }: { kind?: "error" | "info" | "success" | "warning"; children: ReactNode }) {
  const a = ALERT[kind];
  return (
    <motion.div
      initial={{ opacity: 0, y: -4 }}
      animate={{ opacity: 1, y: 0 }}
      role={kind === "error" ? "alert" : "status"}
      className={`flex items-start gap-2.5 rounded-tile border px-4 py-3 text-sm ${a.cls}`}
    >
      <span className="mt-0.5 shrink-0" aria-hidden>{a.icon}</span>
      <div className="min-w-0 break-words">{children}</div>
    </motion.div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-mist" role="status">
      <Loader2 size={16} className="animate-spin text-amber" aria-hidden />
      {label}
    </span>
  );
}

export function PageLoading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="space-y-4" aria-busy="true">
      <div className="h-8 w-56 animate-pulse rounded-tile bg-lab-panel" />
      <div className="grid gap-4 sm:grid-cols-3">
        {[0, 1, 2].map((i) => <div key={i} className="h-24 animate-pulse rounded-panel bg-lab-panel" />)}
      </div>
      <div className="h-64 animate-pulse rounded-panel bg-lab-panel" />
      <span className="sr-only"><Spinner label={label} /></span>
    </div>
  );
}

/* ------------------------------------------------------------------ forms */

export function Field({ label, hint, children, error }: { label: string; hint?: ReactNode; children: ReactNode; error?: string | null }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-semibold text-ink">{label}</span>
      {children}
      {error ? (
        <span className="mt-1 block text-xs text-danger-text" role="alert">{error}</span>
      ) : hint ? (
        <span className="mt-1 block text-xs text-faint">{hint}</span>
      ) : null}
    </label>
  );
}

export const inputClass =
  "w-full rounded-tile border border-line-strong bg-lab-deep px-3 py-2 text-sm text-ink placeholder:text-faint/80 transition focus:border-amber focus:outline-none focus:ring-2 focus:ring-amber/30 disabled:opacity-60";

/* ------------------------------------------------------------------ status */

const STATUS: Record<string, { cls: string; paper: string; icon: ReactNode; text?: string }> = {
  PASS: { cls: "bg-mist text-lab-deep", paper: "bg-paper-muted text-paper", icon: <CheckCircle2 size={13} /> },
  FAIL: { cls: "bg-danger text-lab-deep", paper: "bg-paper-danger text-paper", icon: <XCircle size={13} /> },
  INCONCLUSIVE: { cls: "bg-paper text-paper-ink", paper: "border border-paper-ink/40 text-paper-ink", icon: <CircleHelp size={13} />, text: "UNSURE" },
  COMPLETED: { cls: "border border-mist/50 text-mist", paper: "border border-paper-muted text-paper-muted", icon: <CheckCircle2 size={13} /> },
  PARTIAL: { cls: "border border-amber/60 text-amber", paper: "border border-paper-ink/40 text-paper-ink", icon: <CircleDashed size={13} /> },
  RUNNING: { cls: "bg-amber text-amber-ink", paper: "bg-amber text-amber-ink", icon: <Loader2 size={13} className="animate-spin" /> },
  QUEUED: { cls: "border border-line-strong text-mist", paper: "border border-paper-ink/40 text-paper-ink", icon: <Clock3 size={13} /> },
  ABORTED: { cls: "border border-danger/60 text-danger-text", paper: "border border-paper-danger text-paper-danger", icon: <OctagonX size={13} /> },
  FAILED: { cls: "border border-danger/60 text-danger-text", paper: "border border-paper-danger text-paper-danger", icon: <OctagonX size={13} /> },
  CANCELLED: { cls: "border border-line-strong text-faint", paper: "border border-paper-ink/40 text-paper-ink", icon: <Ban size={13} /> },
};

export function Badge({ value, className = "", paper = false }: { value: Status | RunStatus | string; className?: string; paper?: boolean }) {
  const s = STATUS[value];
  return (
    <span className={`inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 font-mono text-[11px] font-semibold tracking-wide ${s ? (paper ? s.paper : s.cls) : "border border-line-strong text-mist"} ${className}`}>
      {s && <span aria-hidden>{s.icon}</span>}
      {s?.text ?? value}
    </span>
  );
}

const SEVERITY: Record<Severity | "INFO", { bars: number; cls: string; paper: string }> = {
  INFO: { bars: 0, cls: "text-faint", paper: "text-paper-muted" },
  NONE: { bars: 0, cls: "text-faint", paper: "text-paper-muted" },
  LOW: { bars: 1, cls: "text-mist", paper: "text-paper-muted" },
  MEDIUM: { bars: 2, cls: "text-amber", paper: "text-paper-ink" },
  HIGH: { bars: 3, cls: "text-danger-text", paper: "text-paper-danger" },
  CRITICAL: { bars: 4, cls: "text-danger-text font-bold", paper: "text-paper-danger font-bold" },
};

/** Severity as a word plus a 4-step bar meter (readable without colour). */
export function SeverityText({ value, paper = false }: { value: Severity | "INFO"; paper?: boolean }) {
  const s = SEVERITY[value];
  return (
    <span className={`inline-flex items-center gap-1.5 font-mono text-[11px] font-semibold ${paper ? s.paper : s.cls}`}>
      <span className="flex items-end gap-px" aria-hidden>
        {[1, 2, 3, 4].map((i) => (
          <span key={i} className={`w-[3px] rounded-[1px] ${i <= s.bars ? "bg-current" : "bg-current opacity-20"}`} style={{ height: 3 + i * 2 }} />
        ))}
      </span>
      {value}
    </span>
  );
}

/* ------------------------------------------------------------------ dialog */

interface ConfirmOptions { title: string; body?: ReactNode; confirm?: string; danger?: boolean }
const ConfirmCtx = createContext<(o: ConfirmOptions) => Promise<boolean>>(async () => false);

/** Accessible confirm dialog (native <dialog>: focus trap, Esc to close) as a promise. */
export function ConfirmProvider({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [opts, setOpts] = useState<ConfirmOptions | null>(null);
  const resolver = useRef<(v: boolean) => void>(() => {});

  const ask = useCallback((o: ConfirmOptions) => {
    setOpts(o);
    return new Promise<boolean>((res) => { resolver.current = res; });
  }, []);

  useEffect(() => {
    if (opts && ref.current && !ref.current.open) ref.current.showModal();
  }, [opts]);

  const close = (v: boolean) => {
    resolver.current(v);
    ref.current?.close();
    setOpts(null);
  };

  return (
    <ConfirmCtx.Provider value={ask}>
      {children}
      <dialog
        ref={ref}
        onCancel={(e) => { e.preventDefault(); close(false); }}
        aria-labelledby="confirm-title"
        className="m-auto w-[min(92vw,28rem)] rounded-panel border border-line-strong bg-lab-panel p-0 text-ink shadow-2xl"
      >
        <AnimatePresence>
          {opts && (
            <motion.div initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.16 }} className="p-6">
              <h2 id="confirm-title" className="font-display text-lg font-semibold">{opts.title}</h2>
              {opts.body && <div className="mt-2 text-sm text-mist">{opts.body}</div>}
              <div className="mt-6 flex justify-end gap-2">
                <Button variant="ghost" onClick={() => close(false)} autoFocus>Keep it</Button>
                <Button variant={opts.danger ? "danger" : "primary"} onClick={() => close(true)}>{opts.confirm ?? "Confirm"}</Button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </dialog>
    </ConfirmCtx.Provider>
  );
}

export const useConfirm = () => useContext(ConfirmCtx);

/* ------------------------------------------------------------------ helpers */

export function pct(x: number | null | undefined): string {
  return x === null || x === undefined ? "–" : `${Math.round(x * 100)}%`;
}

export function when(iso: string | null): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function ago(iso: string | null): string {
  if (!iso) return "–";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
