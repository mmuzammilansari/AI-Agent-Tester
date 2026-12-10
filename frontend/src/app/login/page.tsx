"use client";
// Sign-in: split screen. The robot side is calm on purpose (idle only); the form side keeps
// the existing Firebase Google + GitHub popup flow from lib/auth.tsx.
import { ArrowLeft, Lock } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { Portrait } from "@/components/lab/Portrait";
import { Alert, Spinner } from "@/components/ui";
import { useAuth } from "@/lib/auth";

function SignIn() {
  const { user, me, loading, error, signIn } = useAuth();
  const router = useRouter();
  const next = useSearchParams().get("next");

  useEffect(() => {
    if (user && me) router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard");
  }, [user, me, next, router]);

  const busy = loading || (user && !error);

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="relative hidden flex-col justify-between overflow-hidden border-r border-line bg-lab-deep p-10 pt-24 lg:flex">
        <div className="lab-grid pointer-events-none absolute inset-0 opacity-40" aria-hidden />
        <Portrait kind="supervisor" state="idle" className="relative h-[58vh]" />
        <div className="relative">
          <p className="eyebrow text-amber">Supervisor on duty</p>
          <p className="mt-3 max-w-md font-display text-2xl font-semibold leading-snug">
            &ldquo;Sign in and I&apos;ll route your first evaluation through the crew.&rdquo;
          </p>
        </div>
      </div>

      <div className="flex items-center justify-center bg-lab px-6 pb-12 pt-24">
        <div className="w-full max-w-sm">
          <p className="eyebrow text-faint">Probelab workspace</p>
          <h1 className="mt-3 font-display text-4xl font-semibold tracking-tight">Sign in to Probelab</h1>
          <p className="mt-2 text-mist">Your evaluations and API keys are private to your account.</p>

          <div className="mt-8 space-y-3" aria-busy={Boolean(busy)}>
            {busy ? (
              <div className="rounded-tile border border-line-strong bg-lab-deep px-4 py-3.5">
                <Spinner label={user ? "Signing you in" : "Loading"} />
              </div>
            ) : (
              <>
                <ProviderButton onClick={() => signIn("google")} icon={<GoogleIcon />} label="Continue with Google" />
                <ProviderButton onClick={() => signIn("github")} icon={<GitHubIcon />} label="Continue with GitHub" />
              </>
            )}
            {error && <Alert>{error}</Alert>}
          </div>

          <p className="mt-8 flex items-start gap-2 text-xs text-faint">
            <Lock size={14} className="mt-0.5 shrink-0" aria-hidden />
            By signing in you agree to only test chatbots you own or have permission to test.
          </p>
          <Link href="/" className="mt-8 inline-flex items-center gap-1.5 text-sm text-mist hover:text-ink">
            <ArrowLeft size={14} aria-hidden /> Back to home
          </Link>
        </div>
      </div>
    </div>
  );
}

function ProviderButton({ onClick, icon, label }: { onClick: () => void; icon: React.ReactNode; label: string }) {
  return (
    <button
      onClick={onClick}
      className="flex w-full items-center gap-3 rounded-tile border border-line-strong bg-lab-deep px-4 py-3.5 text-left text-sm font-semibold text-ink transition hover:border-amber active:scale-[0.99]"
    >
      <span className="grid h-7 w-7 place-items-center rounded-sm bg-paper">{icon}</span>
      {label}
    </button>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="grid min-h-screen place-items-center"><Spinner /></div>}>
      <SignIn />
    </Suspense>
  );
}

function GoogleIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden>
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9 3.5l6.7-6.7C35.6 2.4 30.2 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.8 6C12.4 13.6 17.7 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.2 5.3-4.6 6.9l7.4 5.8c4.3-4 6.9-9.9 6.9-17.2z" />
      <path fill="#FBBC05" d="M10.5 28.7c-.5-1.4-.8-3-.8-4.7s.3-3.2.8-4.7l-7.8-6C1 16.6 0 20.2 0 24s1 7.4 2.7 10.7l7.8-6z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.8-5.8l-7.4-5.8c-2.1 1.4-4.8 2.3-8.4 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.8 6C6.6 42.6 14.6 48 24 48z" />
    </svg>
  );
}

function GitHubIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden fill="#0f3433">
      <path d="M8 0C3.58 0 0 3.58 0 8a8 8 0 0 0 5.47 7.59c.4.07.55-.17.55-.38v-1.34c-2.23.48-2.7-1.07-2.7-1.07-.36-.92-.89-1.17-.89-1.17-.73-.5.06-.49.06-.49.8.06 1.23.83 1.23.83.72 1.22 1.88.87 2.34.66.07-.52.28-.87.5-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48v2.2c0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
    </svg>
  );
}
