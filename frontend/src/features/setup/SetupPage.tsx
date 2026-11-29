import { Navigate, Route, Routes } from "react-router-dom";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { Banner } from "@/components/feedback/feedback";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useReadiness } from "@/features/engagement/api";
import { ReadinessList } from "@/features/engagement/pages/OverviewPage";
import { useJobs } from "@/features/data/api";
import { constitutionHasMembers, MembersPanel, ProfileForm, TeamAndMateriality } from "./components";

function Readiness() {
  const { id } = useEngagementCtx();
  const r = useReadiness(id);
  const jobs = useJobs(id, { limit: 1 });
  if (!r.data) return <Skeleton className="h-48 w-full" />;
  return (
    <div className="flex flex-col gap-4">
      {r.data.ready_for_audit ? (
        <Banner tone="ok" title="Ready for audit procedures">
          Every blocking item is done. Run procedures from the header.
        </Banner>
      ) : (
        <Banner tone="warn" title="Not ready for audit procedures yet">
          Fix the blocking items below. Each links to the place that fixes it.
        </Banner>
      )}
      <Panel title="Checklist" bodyClassName="p-0">
        <ReadinessList engagementId={id} items={r.data.items} latestJobId={jobs.data?.items[0]?.id} />
      </Panel>
    </div>
  );
}

export default function SetupPage() {
  const { id, client, locked, activeSnapshot } = useEngagementCtx();
  const base = `/e/${id}/setup`;
  const hasMembers = constitutionHasMembers(client?.constitution);
  return (
    <EPage title="Setup" subtitle="The client's declarations, people and materiality for this year.">
      <LinkTabs
        tabs={[
          { to: `${base}/profile`, label: "Profile" },
          ...(hasMembers ? [{ to: `${base}/members`, label: "Members" }] : []),
          { to: `${base}/team`, label: "Team and materiality" },
          { to: `${base}/readiness`, label: "Readiness" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to={`${base}/profile`} replace />} />
        <Route
          path="profile"
          element={
            <Panel title="Profile">
              <ProfileForm engagementId={id} locked={locked} />
            </Panel>
          }
        />
        <Route
          path="members"
          element={
            hasMembers ? (
              <MembersPanel
                engagementId={id}
                constitution={client?.constitution}
                locked={locked}
                hasSnapshot={!!activeSnapshot}
              />
            ) : (
              <Banner tone="info" title="No members for this constitution">
                Members are recorded for firms, LLPs, HUFs, AOPs, BOIs and trusts.
              </Banner>
            )
          }
        />
        <Route path="team" element={<TeamAndMateriality engagementId={id} locked={locked} />} />
        <Route path="readiness" element={<Readiness />} />
      </Routes>
    </EPage>
  );
}
