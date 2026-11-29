import * as React from "react";
import { useNavigate, useSearchParams, Navigate } from "react-router-dom";
import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/form-controls";
import { Logo } from "@/app/AppShell";
import { useDevLogin } from "@/features/home/api";
import { getRecentUsers, setSession, useSession } from "../session";
import { queryClient } from "@/app/providers";

export default function LoginPage() {
  const session = useSession();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const next = params.get("next") || "/";
  const [email, setEmail] = React.useState("");
  const login = useDevLogin();
  const recent = React.useMemo(() => getRecentUsers(), []);

  if (session) return <Navigate to={next} replace />;

  const submit = (value: string) => {
    const v = value.trim();
    if (!v) return;
    login.mutate(v, {
      onSuccess: (s) => {
        queryClient.clear();
        setSession({
          userId: s.user.id,
          email: s.user.email,
          role: s.user.role,
          firmId: s.firm.id,
          firmName: s.firm.name,
        });
        navigate(next.startsWith("/") ? next : "/", { replace: true });
      },
    });
  };

  const error = login.error instanceof ApiError ? login.error.detail : login.error ? "Sign-in failed." : null;

  return (
    <main className="grid min-h-dvh place-items-center bg-paper px-4 py-10">
      <div className="w-full max-w-[400px]">
        <Logo className="mb-10" />
        <h1 className="text-title font-medium text-ink">Sign in</h1>
        <p className="mt-1 text-body text-muted">Tax audit workbench for chartered accountants.</p>
        <form
          className="mt-8 flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            submit(email);
          }}
        >
          <Field label="Work e-mail" htmlFor="email" error={error}>
            <Input
              id="email"
              type="email"
              autoComplete="email"
              autoFocus
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@yourfirm.in"
              aria-invalid={!!error}
              className="h-10"
            />
          </Field>
          <Button type="submit" variant="primary" size="lg" loading={login.isPending}>
            Continue
          </Button>
        </form>
        {recent.length > 0 && (
          <div className="mt-8">
            <h2 className="mb-2 text-meta text-muted">Recent on this computer</h2>
            <ul className="flex flex-col divide-y divide-rule rounded-panel border border-rule bg-surface">
              {recent.map((r) => (
                <li key={r.email}>
                  <button
                    type="button"
                    className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-sunk"
                    onClick={() => {
                      setEmail(r.email);
                      submit(r.email);
                    }}
                  >
                    <span className="truncate text-body text-ink">{r.email}</span>
                    <span className="truncate text-meta text-muted">{r.firmName}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="mt-10 border-t border-rule pt-4 text-meta text-muted">
          Development sign-in — password sign-in arrives with real authentication.
        </p>
      </div>
    </main>
  );
}
