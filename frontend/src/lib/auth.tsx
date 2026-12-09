"use client";
// Who is signed in, for the whole app. After Firebase signs someone in, we call
// POST /auth/session once so the backend creates or refreshes their user row.
import {
  onAuthStateChanged, signInWithPopup, signOut as fbSignOut, type AuthProvider as FbProvider, type User,
} from "firebase/auth";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, post, errorMessage } from "./api";
import { firebaseAuth, firebaseConfigured, githubProvider, googleProvider } from "./firebase";
import type { Me } from "./types";

interface AuthState {
  user: User | null;
  me: Me | null;            // our own user record, incl. is_admin
  loading: boolean;
  error: string | null;
  signIn: (which: "google" | "github") => Promise<void>;
  signOut: () => Promise<void>;
}

const Ctx = createContext<AuthState | null>(null);

const FRIENDLY: Record<string, string> = {
  "auth/popup-closed-by-user": "",
  "auth/cancelled-popup-request": "",
  "auth/popup-blocked": "Your browser blocked the sign-in window. Allow pop-ups for this site and try again.",
  "auth/account-exists-with-different-credential":
    "You already signed up with the same email using the other button. Use that one.",
  "auth/operation-not-allowed": "This sign-in method is not turned on in the Firebase console.",
  "auth/unauthorized-domain": "This site's domain is not in Firebase > Authentication > Settings > Authorized domains.",
};

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!firebaseConfigured) {
      setError("Firebase is not configured: copy env.local.example to .env.local and fill it in.");
      setLoading(false);
      return;
    }
    return onAuthStateChanged(firebaseAuth(), async (u) => {
      if (u) {
        try {
          setMe(await post<Me>("/auth/session"));
          setError(null);
        } catch (e) {
          setError(errorMessage(e));
          if (e instanceof ApiError && e.status === 403) {   // blocked by an admin: sign out
            await fbSignOut(firebaseAuth());
            setLoading(false);
            return;
          }
        }
      } else {
        setMe(null);
      }
      setUser(u);
      setLoading(false);
    });
  }, []);

  const signIn = useCallback(async (which: "google" | "github") => {
    setError(null);
    try {
      const provider: FbProvider = which === "google" ? googleProvider : githubProvider;
      await signInWithPopup(firebaseAuth(), provider);
    } catch (e) {
      const code = (e as { code?: string }).code || "";
      const msg = code in FRIENDLY ? FRIENDLY[code] : errorMessage(e);
      if (msg) setError(msg);
    }
  }, []);

  const signOut = useCallback(async () => {
    await fbSignOut(firebaseAuth());
  }, []);

  return <Ctx.Provider value={{ user, me, loading, error, signIn, signOut }}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside <AuthProvider>");
  return v;
}

/** Pages that need a signed-in user: send everyone else to the sign-in page. */
export function useRequireAuth(): AuthState {
  const auth = useAuth();
  const router = useRouter();
  const path = usePathname();
  useEffect(() => {
    if (!auth.loading && !auth.user) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [auth.loading, auth.user, router, path]);
  return auth;
}
