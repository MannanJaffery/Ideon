import { PageHeader, EmptyState } from "../../components/states";

export default function HistoryPage() {
  return (
    <div>
      <PageHeader title="History" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
