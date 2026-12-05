import { PageHeader, EmptyState } from "../../components/states";

export default function DiscoverPage() {
  return (
    <div>
      <PageHeader title="Discover" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
