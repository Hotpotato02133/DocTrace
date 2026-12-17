import { lazy, Suspense, useState } from "react";
import { Loader2 } from "lucide-react";
import * as api from "../lib/api";
import type { UserPublic } from "../types/api";

// Code-split, same rationale as ChatView's use of this component: three.js
// is sizeable and purely decorative, so it must never block the auth screen.
const GeminiOrb = lazy(() => import("./GeminiOrb"));

interface AuthScreenProps {
  onAuthenticated: (user: UserPublic) => void;
  demoMode: boolean;
  /** Why the user landed here, e.g. their session ended. */
  notice: string | null;
}

export default function AuthScreen({ onAuthenticated, demoMode, notice }: AuthScreenProps) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const authenticate = async (request: () => Promise<UserPublic>) => {
    setError(null);
    setIsSubmitting(true);
    try {
      onAuthenticated(await request());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void authenticate(() =>
      mode === "login"
        ? api.login({ email, password })
        : api.signup({ email, password, display_name: displayName })
    );
  };

  return (
    <div className="flex h-screen w-full items-center justify-center bg-surface-light px-4
      dark:bg-surface-dark">
      <div className="w-full max-w-sm rounded-2xl border border-border-light bg-card-light p-8
        shadow-xl dark:border-border-dark dark:bg-card-dark">
        <div className="text-center">
          <Suspense
            fallback={
              <div
                className="mx-auto mb-3 rounded-full bg-gradient-to-br from-accent to-verified opacity-70"
                style={{ width: 56, height: 56 }}
              />
            }
          >
            <GeminiOrb size={56} className="mx-auto mb-3" />
          </Suspense>
          <h1 className="text-xl font-bold text-slate-900 dark:text-ink-dark">
            {mode === "login" ? "Welcome back" : "Create your account"}
          </h1>
          <p className="mt-1 text-sm text-muted-light dark:text-muted-dark">
            {mode === "login"
              ? "Sign in to pick up your DocTrace conversations."
              : "Your chat history stays private to your account."}
          </p>
        </div>

        {notice && (
          <p className="mt-4 text-center text-sm text-amber-700 dark:text-amber-400">{notice}</p>
        )}

        {demoMode && (
          <div className="mt-6">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => void authenticate(api.continueAsGuest)}
              className="w-full rounded-xl border border-accent py-2.5 text-sm font-semibold
                text-accent transition-colors hover:bg-accent/10 disabled:cursor-not-allowed
                disabled:opacity-60"
            >
              Try it as a guest
            </button>
            <p className="mt-4 text-center text-xs text-muted-light dark:text-muted-dark">
              or use an account
            </p>
          </div>
        )}

        <form onSubmit={handleSubmit} className={`${demoMode ? "mt-4" : "mt-6"} space-y-3`}>
          {mode === "signup" && (
            <input
              type="text"
              required
              minLength={1}
              maxLength={80}
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Display name"
              autoComplete="name"
              className="w-full rounded-xl border border-border-light bg-transparent px-3.5 py-2.5
                text-sm outline-none transition-colors focus:border-accent dark:border-border-dark
                dark:text-ink-dark"
            />
          )}
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Email"
            autoComplete="email"
            className="w-full rounded-xl border border-border-light bg-transparent px-3.5 py-2.5
              text-sm outline-none transition-colors focus:border-accent dark:border-border-dark
              dark:text-ink-dark"
          />
          <input
            type="password"
            required
            minLength={mode === "signup" ? 8 : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={mode === "signup" ? "Password (min. 8 characters)" : "Password"}
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            className="w-full rounded-xl border border-border-light bg-transparent px-3.5 py-2.5
              text-sm outline-none transition-colors focus:border-accent dark:border-border-dark
              dark:text-ink-dark"
          />

          {error && <p className="text-sm text-red-500">{error}</p>}

          <button
            type="submit"
            disabled={isSubmitting}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-accent py-2.5
              text-sm font-semibold text-white transition-colors hover:bg-accent-hover
              disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isSubmitting && <Loader2 size={16} className="animate-spin" />}
            {mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>

        <button
          type="button"
          onClick={() => {
            setMode((m) => (m === "login" ? "signup" : "login"));
            setError(null);
          }}
          className="mt-4 w-full text-center text-sm text-muted-light hover:text-accent
            dark:text-muted-dark"
        >
          {mode === "login" ? "New to DocTrace? Create an account" : "Already have an account? Sign in"}
        </button>
      </div>
    </div>
  );
}
