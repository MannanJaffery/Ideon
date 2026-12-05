import { PageHeader, EmptyState } from "../../components/states";

export default function ProfilePage() {
  return (
    <div>
      <PageHeader title="Profile" />
      <EmptyState title="Coming up" description="This screen is wired into the shell and lands in the next step." />
    </div>
  );
}
