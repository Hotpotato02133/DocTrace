import { useState } from "react";
import { Loader2 } from "lucide-react";
import * as api from "../lib/api";
import type { UserPublic } from "../types/api";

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
    <div className="flex min-h-screen w-full items-center justify-center bg-ground px-4 py-8">
      <div className="w-full max-w-[380px] rounded-md border border-border bg-surface p-7">
        <div className="mb-6 flex items-center justify-between border-b border-rule pb-5">
          <div>
            <img
              src="/logo_light.png"
              alt="DocTrace"
              className="block h-6 dark:hidden"
            />
            <img
              src="/logo_dark.png"
              alt="DocTrace"
              className="hidden h-6 dark:block"
            />
          </div>
          <span className="font-mono text-[11px] text-muted">Verifiable RAG</span>
        </div>

        <h1 className="text-[20px] font-semibold tracking-tight text-ink">
          {mode === "login" ? "Sign in to workspace" : "Create workspace account"}
        </h1>
        <p className="mt-1 text-[13px] text-muted">
          {mode === "login"
            ? "Access your indexed documents and verified conversation history."
            : "Your documents and citation history remain private to your account."}
        </p>

        {notice && (
          <div
            role="status"
            className="mt-4 rounded border border-warning/30 bg-warning/10 px-3 py-2 text-[12px]
              text-warning"
          >
            {notice}
          </div>
        )}

        {demoMode && (
          <div className="mt-5">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => void authenticate(api.continueAsGuest)}
              className="w-full rounded border border-border bg-raised px-3 py-2 text-[13px]
                font-medium text-ink transition-colors hover:border-accent/60 hover:bg-raised/80
                disabled:cursor-not-allowed disabled:opacity-60"
            >
              Continue as guest
            </button>
            <div className="my-4 flex items-center gap-3">
              <div className="h-px flex-1 bg-rule" />
              <span className="font-mono text-[11px] text-muted">or sign in with email</span>
              <div className="h-px flex-1 bg-rule" />
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit} className={`${demoMode ? "mt-0" : "mt-5"} space-y-3`}>
          {mode === "signup" && (
            <div>
              <label htmlFor="auth-name" className="mb-1 block text-[12px] font-medium text-muted">
                Display name
              </label>
              <input
                id="auth-name"
                type="text"
                required
                minLength={1}
                maxLength={80}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Jane Doe"
                autoComplete="name"
                className="w-full rounded border border-border bg-ground px-3 py-2 text-[13px]
                  text-ink outline-none transition-colors placeholder:text-muted/60
                  focus:border-accent"
              />
            </div>
          )}

          <div>
            <label htmlFor="auth-email" className="mb-1 block text-[12px] font-medium text-muted">
              Email address
            </label>
            <input
              id="auth-email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@company.com"
              autoComplete="email"
              className="w-full rounded border border-border bg-ground px-3 py-2 text-[13px]
                text-ink outline-none transition-colors placeholder:text-muted/60
                focus:border-accent"
            />
          </div>

          <div>
            <label htmlFor="auth-password" className="mb-1 block text-[12px] font-medium text-muted">
              Password
            </label>
            <input
              id="auth-password"
              type="password"
              required
              minLength={mode === "signup" ? 8 : undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === "signup" ? "Minimum 8 characters" : "Enter password"}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              className="w-full rounded border border-border bg-ground px-3 py-2 text-[13px]
                text-ink outline-none transition-colors placeholder:text-muted/60
                focus:border-accent"
            />
          </div>

          {error && (
            <p role="alert" className="text-[12px] text-danger">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={isSubmitting}
            className="mt-1 flex w-full items-center justify-center gap-2 rounded bg-ink py-2
              text-[13px] font-semibold text-surface transition-opacity hover:opacity-90
              disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isSubmitting && <Loader2 size={14} className="animate-spin" />}
            {mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>

        <div className="mt-5 border-t border-rule pt-4 text-center">
          <button
            type="button"
            onClick={() => {
              setMode((m) => (m === "login" ? "signup" : "login"));
              setError(null);
            }}
            className="text-[12px] text-muted transition-colors hover:text-ink"
          >
            {mode === "login" ? "Need an account? Create one" : "Already have an account? Sign in"}
          </button>
        </div>
      </div>
    </div>
  );
}
