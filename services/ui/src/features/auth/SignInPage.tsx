import * as React from "react";
import { Link, useLocation } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { AlertCircle, Info } from "lucide-react";
import { z } from "zod";
import { api, ApiError, errorMessage } from "../../api";
import { useAuth } from "../../auth/AuthProvider";
import { Button } from "../../components/ui/button";
import { Field, Input } from "../../components/ui/form";
import { AuthLayout, PasswordInput } from "./AuthLayout";

const schema = z.object({
  email: z.string().trim().min(1, "Enter your email address.").email("Enter a valid email address."),
  password: z.string().min(1, "Enter your password."),
});
type Values = z.infer<typeof schema>;

export function SignInPage() {
  const { signIn, sessionExpired } = useAuth();
  const location = useLocation();
  const [formError, setFormError] = React.useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { email: "", password: "" } });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: (v: Values) => api.login(v.email, v.password),
    onSuccess: (res, v) => signIn(res.access_token, { user_id: res.user_id, email: v.email }),
    onError: (err) => {
      if (err instanceof ApiError && err.kind === "unauthorized") {
        setFormError("Incorrect email or password. Check your details and try again.");
        form.setFocus("password");
      } else {
        setFormError(errorMessage(err));
      }
    },
  });

  return (
    <AuthLayout
      title="Welcome back"
      subtitle="Sign in to validate ideas and pick up where you left off."
      footer={
        <>
          New to Ideon?{" "}
          <Link to="/signup" state={location.state} className="font-medium text-primary hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      {sessionExpired && !formError && (
        <div role="status" className="flex items-start gap-2 rounded-lg border border-info-border bg-info-soft p-3 text-sm text-info">
          <Info className="mt-0.5 size-4 shrink-0" />
          Your session expired. Please sign in again.
        </div>
      )}
      <form
        noValidate
        className="space-y-4"
        onSubmit={form.handleSubmit((v) => {
          setFormError(null);
          mutation.mutate(v);
        })}
      >
        {formError && (
          <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger-border bg-danger-soft p-3 text-sm text-danger">
            <AlertCircle className="mt-0.5 size-4 shrink-0" />
            <span>{formError}</span>
          </div>
        )}
        <Field label="Email" htmlFor="email" error={errors.email?.message}>
          <Input
            id="email"
            type="email"
            autoComplete="email"
            inputMode="email"
            placeholder="you@university.edu"
            aria-invalid={!!errors.email}
            aria-describedby={errors.email ? "email-error" : undefined}
            {...form.register("email")}
          />
        </Field>
        <Field label="Password" htmlFor="password" error={errors.password?.message}>
          <PasswordInput
            id="password"
            autoComplete="current-password"
            placeholder="Your password"
            aria-invalid={!!errors.password}
            aria-describedby={errors.password ? "password-error" : undefined}
            {...form.register("password")}
          />
        </Field>
        <Button type="submit" className="w-full" size="lg" loading={mutation.isPending}>
          {mutation.isPending ? "Signing in..." : "Sign in"}
        </Button>
      </form>
    </AuthLayout>
  );
}
