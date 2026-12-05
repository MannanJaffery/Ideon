import { PageHeader, EmptyState } from "../../components/states";

export function SignInPage() {
  return (
    <div>
      <PageHeader title="Sign in" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
