"use client";
import { useEffect } from "react";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => console.error(error), [error]);
  return (
    <div className="grid min-h-[60vh] place-items-center px-6 text-center" role="alert">
      <div>
        <p className="eyebrow text-danger-text">System fault</p>
        <h1 className="mt-3 font-display text-4xl font-semibold tracking-tight">Something broke in the lab.</h1>
        <p className="mx-auto mt-3 max-w-md text-mist">{error.message || "An unexpected error happened while showing this page."}</p>
        <button onClick={reset} className="mt-8 rounded-tile bg-amber px-4 py-2 text-sm font-semibold text-amber-ink">Try again</button>
      </div>
    </div>
  );
}
