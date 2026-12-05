import * as React from "react";
import { Link, useLocation } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { z } from "zod";
import { api, ApiError, errorMessage } from "../../api";
import { useAuth } from "../../auth/AuthProvider";
import { Button } from "../../components/ui/button";
import { Field, Input } from "../../components/ui/form";
import { AuthLayout, PasswordInput, StrengthMeter } from "./AuthLayout";

const schema = z
  .object({
    email: z.string().trim().min(1, "Enter your email address.").email("Enter a valid email address."),
    password: z.string().min(8, "Password must be at least 8 characters."),
    confirm: z.string().min(1, "Confirm your password."),
  })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "Passwords do not match." });
type Values = z.infer<typeof schema>;

export function SignUpPage() {
  const { signIn } = useAuth();
  const location = useLocation();
  const [formError, setFormError] = React.useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "", confirm: "" },
    mode: "onTouched",
  });
  const { errors } = form.formState;
  const password = form.watch("password");

  const mutation = useMutation({
    mutationFn: (v: Values) => api.register(v.email, v.password),
    onSuccess: (res, v) => signIn(res.access_token, { user_id: res.user_id, email: v.email }),
    onError: (err) => {
      if (err instanceof ApiError && err.kind === "conflict") {
        form.setError("email", { message: "An account with this email already exists. Try signing in instead." });
        form.setFocus("email");
      } else {
        setFormError(errorMessage(err));
      }
    },
  });

  return (
    <AuthLayout
      title="Create your account"
      subtitle="Free to start. Takes under a minute."
      footer={
        <>
          Already have an account?{" "}
          <Link to="/signin" state={location.state} className="font-medium text-primary hover:underline">
            Sign in
          </Link>
        </>
      }
    >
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
            {...form.register("email", { onChange: () => form.clearErrors("email") })}
          />
        </Field>
        <div className="space-y-2">
          <Field label="Password" htmlFor="password" error={errors.password?.message}>
            <PasswordInput
              id="password"
              autoComplete="new-password"
              placeholder="At least 8 characters"
              aria-invalid={!!errors.password}
              aria-describedby={errors.password ? "password-error" : undefined}
              {...form.register("password")}
            />
          </Field>
          <StrengthMeter password={password} />
        </div>
        <Field label="Confirm password" htmlFor="confirm" error={errors.confirm?.message}>
          <PasswordInput
            id="confirm"
            autoComplete="new-password"
            placeholder="Repeat your password"
            aria-invalid={!!errors.confirm}
            aria-describedby={errors.confirm ? "confirm-error" : undefined}
            {...form.register("confirm")}
          />
        </Field>
        <Button type="submit" className="w-full" size="lg" loading={mutation.isPending}>
          {mutation.isPending ? "Creating account..." : "Create account"}
        </Button>
      </form>
    </AuthLayout>
  );
}
