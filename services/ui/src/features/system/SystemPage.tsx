import { PageHeader, EmptyState } from "../../components/states";

export default function SystemPage() {
  return (
    <div>
      <PageHeader title="System & Ops" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
