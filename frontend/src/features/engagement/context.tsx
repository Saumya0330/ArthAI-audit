import * as React from "react";
import type { ClientDetail, Engagement, Snapshot } from "@/api/types";

export interface EngagementCtx {
  id: string;
  engagement: Engagement;
  client: ClientDetail | undefined;
  /** signed_off / archived: write controls are disabled (FRONTEND_PLAN §6.6). */
  locked: boolean;
  activeSnapshot: Snapshot | null;
  aiEnabled: boolean;
  /** Open the run dialog, optionally preselecting stages. */
  openRun: (preselect?: string[]) => void;
}

export const EngagementContext = React.createContext<EngagementCtx | null>(null);

export function useEngagementCtx(): EngagementCtx {
  const c = React.useContext(EngagementContext);
  if (!c) throw new Error("useEngagementCtx outside EngagementShell");
  return c;
}

export const LOCKED_TOOLTIP = "Engagement is signed off";
