import Link from "next/link";

export default function NotFound() {
  return (
    <div className="lab-grid grid min-h-[70vh] place-items-center px-6 text-center">
      <div>
        <p className="eyebrow text-faint">Error 404 · station not found</p>
        <h1 className="mt-3 font-display text-5xl font-semibold tracking-tight">Nothing on this platform.</h1>
        <p className="mt-3 text-mist">The page you asked for does not exist or was moved.</p>
        <div className="mt-8 flex justify-center gap-3">
          <Link href="/dashboard" className="rounded-tile bg-amber px-4 py-2 text-sm font-semibold text-amber-ink">Go to workspace</Link>
          <Link href="/" className="rounded-tile border border-line-strong px-4 py-2 text-sm font-semibold">Home</Link>
        </div>
      </div>
    </div>
  );
}
