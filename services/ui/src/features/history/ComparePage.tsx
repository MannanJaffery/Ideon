import { PageHeader, EmptyState } from "../../components/states";

export default function ComparePage() {
  return (
    <div>
      <PageHeader title="Compare" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
