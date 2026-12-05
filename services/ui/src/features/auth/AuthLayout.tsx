import * as React from "react";
import { BarChart3, Eye, EyeOff, ListChecks, ShieldCheck, Sparkles } from "lucide-react";
import { Logo } from "../../components/layout/AppShell";
import { Input } from "../../components/ui/form";
import { cn } from "../../lib/utils";

const POINTS = [
  { icon: ListChecks, title: "Evidence-first verdicts", text: "Every score links to a real source quote you can open and check." },
  { icon: ShieldCheck, title: "Four hard gates", text: "Evidence, feasibility, risk and duplicate checks run before any score counts." },
  { icon: BarChart3, title: "See every step", text: "Watch each agent, tool call, token and dollar as your idea is validated." },
];

export function AuthLayout({ title, subtitle, children, footer }: {
  title: string;
  subtitle: string;
  children: React.ReactNode;
  footer: React.ReactNode;
}) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      <section
        aria-hidden={false}
        className="relative hidden flex-col justify-between overflow-hidden bg-gradient-to-br from-indigo-700 via-indigo-600 to-violet-600 p-12 text-white lg:flex"
      >
        <div className="flex items-center gap-2.5">
          <span className="grid size-9 place-items-center rounded-lg bg-white/15 ring-1 ring-white/30">
            <Sparkles className="size-4" aria-hidden />
          </span>
          <span className="text-xl font-semibold tracking-tight">Ideon</span>
        </div>
        <div className="max-w-md space-y-8">
          <div className="space-y-3">
            <h2 className="text-3xl font-semibold leading-tight tracking-tight">
              Know if your project idea is worth building. Before you build it.
            </h2>
            <p className="text-indigo-100">
              A team of AI agents researches the market, debates your idea and returns a transparent Go / No-Go verdict
              tuned to your skills and time.
            </p>
          </div>
          <ul className="space-y-5">
            {POINTS.map(({ icon: Icon, title: t, text }) => (
              <li key={t} className="flex gap-3">
                <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-md bg-white/15">
                  <Icon className="size-4" aria-hidden />
                </span>
                <div>
                  <p className="font-medium">{t}</p>
                  <p className="text-sm text-indigo-100">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-indigo-200">Built for students choosing capstones, portfolio and startup projects.</p>
        <div className="pointer-events-none absolute -right-24 -top-24 size-80 rounded-full bg-white/10 blur-3xl" />
      </section>

      <main className="flex flex-col justify-center px-5 py-10 sm:px-12">
        <div className="mx-auto w-full max-w-sm space-y-6">
          <Logo className="lg:hidden" />
          <div className="space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
            <p className="text-sm text-muted-foreground">{subtitle}</p>
          </div>
          {children}
          <p className="text-center text-sm text-muted-foreground">{footer}</p>
        </div>
      </main>
    </div>
  );
}

export const PasswordInput = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => {
    const [show, setShow] = React.useState(false);
    return (
      <div className="relative">
        <Input ref={ref} type={show ? "text" : "password"} className={cn("pr-10", className)} {...props} />
        <button
          type="button"
          onClick={() => setShow((s) => !s)}
          aria-label={show ? "Hide password" : "Show password"}
          aria-pressed={show}
          className="absolute right-1 top-1/2 grid size-7 -translate-y-1/2 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
        </button>
      </div>
    );
  },
);
PasswordInput.displayName = "PasswordInput";

export interface Strength {
  score: 0 | 1 | 2 | 3;
  label: string;
  hint: string;
}

export function passwordStrength(pw: string): Strength {
  if (!pw) return { score: 0, label: "", hint: "Use at least 8 characters." };
  let points = 0;
  if (pw.length >= 8) points++;
  if (pw.length >= 12) points++;
  if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) points++;
  if (/\d/.test(pw)) points++;
  if (/[^A-Za-z0-9]/.test(pw)) points++;
  if (pw.length < 8) return { score: 1, label: "Too short", hint: `${8 - pw.length} more character${8 - pw.length === 1 ? "" : "s"} needed.` };
  if (points <= 2) return { score: 1, label: "Weak", hint: "Add numbers, symbols or mixed case." };
  if (points <= 3) return { score: 2, label: "Good", hint: "Add a symbol or more length to make it stronger." };
  return { score: 3, label: "Strong", hint: "Nice. This is a strong password." };
}

export function StrengthMeter({ password }: { password: string }) {
  const s = passwordStrength(password);
  const color = s.score === 3 ? "bg-success" : s.score === 2 ? "bg-warning" : "bg-danger";
  return (
    <div className="space-y-1.5" aria-live="polite">
      <div className="flex gap-1" aria-hidden>
        {[1, 2, 3].map((i) => (
          <span key={i} className={cn("h-1.5 flex-1 rounded-full", s.score >= i && password ? color : "bg-slate-200")} />
        ))}
      </div>
      <p className="text-xs text-muted-foreground" data-testid="password-hint">
        {s.label && <span className="font-medium text-foreground">{s.label}. </span>}
        {s.hint}
      </p>
    </div>
  );
}
