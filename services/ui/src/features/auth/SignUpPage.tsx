import { PageHeader, EmptyState } from "../../components/states";

export function SignUpPage() {
  return (
    <div>
      <PageHeader title="Sign up" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
