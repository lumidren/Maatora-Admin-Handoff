// tasks/T003 · P002: email and password, one primary "Sign in" button, one error banner, a notice
// when the session expired, and no Sign up or Forgot password links.
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { Navigate, useNavigate, useSearchParams } from "react-router";

import { useLogin, useMe } from "@/api/auth.api";
import { ApiError } from "@/api/client";
import { Field } from "@/components/form";
import { useDocumentTitle } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { type SignInForm, signInSchema } from "@/schemas/auth.schema";

export function SignInPage() {
  const me = useMe();
  const login = useLogin();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const expired = params.get("expired") === "1";
  const form = useForm<SignInForm>({
    resolver: zodResolver(signInSchema),
    defaultValues: { email: "", password: "" },
  });
  const e = form.formState.errors;
  useDocumentTitle("Sign in");

  if (me.isSuccess) return <Navigate to="/companies" replace />;

  const submit = form.handleSubmit((v) =>
    login.mutate(v, {
      onSuccess: () => navigate("/companies", { replace: true }),
      onError: () => form.resetField("password"),
    }),
  );

  // One banner for every refusal, so it never tells which part was wrong (P002).
  const banner =
    login.error instanceof ApiError && login.error.status !== 0 && login.error.status < 500
      ? login.error.message
      : login.error
        ? "Couldn't reach the server. Check the connection and try again."
        : null;

  return (
    <main className="flex min-h-dvh items-center justify-center bg-muted p-6">
      <Card className="w-full max-w-md gap-6">
        <div className="flex flex-col gap-1">
          <span className="text-lg font-bold">Maatora</span>
          <h1 className="text-xl font-bold">Sign in to the admin dashboard</h1>
        </div>
        {expired && !banner ? (
          <p role="status" className="rounded-md bg-warning-subtle p-4 text-sm text-warning">
            Your session expired. Sign in again to continue.
          </p>
        ) : null}
        {banner ? (
          <p role="alert" className="rounded-md bg-destructive-subtle p-4 text-sm text-destructive">
            {banner}
          </p>
        ) : null}
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <Field id="signin-email" label="Email" required error={e.email?.message}>
            <Input type="email" autoComplete="username" autoFocus {...form.register("email")} />
          </Field>
          <Field id="signin-password" label="Password" required error={e.password?.message}>
            <Input type="password" autoComplete="current-password" {...form.register("password")} />
          </Field>
          <Button type="submit" variant="primary" disabled={login.isPending}>
            Sign in
          </Button>
        </form>
      </Card>
    </main>
  );
}
