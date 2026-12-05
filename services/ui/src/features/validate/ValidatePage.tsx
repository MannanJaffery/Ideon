import { PageHeader, EmptyState } from "../../components/states";

export default function ValidatePage() {
  return (
    <div>
      <PageHeader title="Validate" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
