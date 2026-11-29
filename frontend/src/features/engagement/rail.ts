/**
 * Phase rail model (FRONTEND_PLAN §5.3) with item status derived per §6.2. Stage-backed items
 * read GET /stage-status; non-stage items read readiness, mapping, review and exports.
 */
import type { LucideIcon } from "lucide-react";
import {
  BookOpen,
  Boxes,
  Briefcase,
  CalendarDays,
  ClipboardCheck,
  Coins,
  Database,
  FileBarChart,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  Flag,
  LayoutDashboard,
  Layers,
  ListChecks,
  MessageSquareText,
  Package,
  Receipt,
  Scale,
  Search,
  Inbox,
  Users,
  Wallet,
} from "lucide-react";
import type { ExportJob, MappingSummary, Readiness, ReviewDashboard, StageStatus } from "@/api/types";
import type { StepState } from "@/components/data/display";
import { combinedState, openHighMedium, stageState } from "@/lib/stages";

export interface RailItem {
  key: string;
  label: string;
  to: string;
  icon: LucideIcon;
  state: StepState;
  badge?: number;
  tooltip?: string;
}
export interface RailPhase {
  key: string;
  label: string;
  items: RailItem[];
}

export interface RailInputs {
  readiness?: Readiness;
  stages?: StageStatus[];
  mapping?: MappingSummary;
  review?: ReviewDashboard;
  exports?: ExportJob[];
  teamEntered?: boolean;
  engagementStatus: string;
  hasSnapshot: boolean;
  aiEnabled: boolean;
}

function readinessState(r: Readiness | undefined, keys: string[]): StepState {
  if (!r) return "todo";
  const items = r.items.filter((i) => keys.includes(i.key));
  if (!items.length) return "todo";
  if (items.every((i) => i.status === "ok")) return "done";
  if (items.some((i) => i.status === "missing" && i.blocking)) return "attention";
  return "progress";
}

export function buildRail(x: RailInputs): RailPhase[] {
  const st = (k: string) => x.stages?.find((s) => s.stage_key === k);
  const stageItem = (key: string, label: string, to: string, icon: LucideIcon, stageKeys: string[]): RailItem => {
    const list = stageKeys.map(st);
    const state = stageKeys.length === 1 ? stageState(list[0]) : combinedState(list);
    const badge = list.reduce((a, s) => a + openHighMedium(s), 0) || undefined;
    const stale = list.find((s) => s?.stale);
    return {
      key,
      label,
      to,
      icon,
      state,
      badge,
      tooltip: stale ? `Needs re-run: ${stale.stale_reasons.join(", ").toLowerCase().replace(/_/g, " ")}` : undefined,
    };
  };

  const snapState: StepState = !x.hasSnapshot
    ? "todo"
    : x.readiness?.items.find((i) => i.key === "warnings_dispositioned")?.status === "ok"
      ? "done"
      : "attention";
  const explorerState: StepState = x.hasSnapshot ? "done" : "todo";
  const mappingState: StepState =
    x.mapping?.approved && x.mapping.coverage_ok
      ? st("m5.mapping_review")?.stale
        ? "stale"
        : "done"
      : x.mapping?.draft || x.mapping?.approved
        ? "progress"
        : "todo";

  const openFindings = (x.stages ?? []).reduce((a, s) => a + openHighMedium(s), 0);
  const anyRun = (x.stages ?? []).some((s) => s.head);
  const findingsState: StepState = !anyRun ? "todo" : openFindings > 0 ? "progress" : "done";
  const reviewState: StepState =
    x.engagementStatus === "signed_off" || x.engagementStatus === "archived"
      ? "done"
      : x.engagementStatus === "under_review"
        ? "progress"
        : "todo";
  const exportsState: StepState = x.exports?.some((j) => (j.type ?? "") === "full_pack_zip" && j.status === "completed")
    ? "done"
    : x.exports?.some((j) => j.status === "running" || j.status === "queued")
      ? "running"
      : x.exports?.length
        ? "progress"
        : "todo";

  const phases: RailPhase[] = [
    {
      key: "setup",
      label: "Setup",
      items: [
        {
          key: "overview",
          label: "Overview",
          to: "",
          icon: LayoutDashboard,
          state: x.readiness?.ready_for_audit
            ? "done"
            : readinessState(x.readiness, ["client_valid", "client_scope", "profile", "members"]) === "attention"
              ? "attention"
              : "progress",
        },
        {
          key: "profile",
          label: "Profile and members",
          to: "setup/profile",
          icon: Users,
          state: readinessState(x.readiness, ["client_valid", "members", "profile"]),
        },
        {
          key: "team",
          label: "Team and materiality",
          to: "setup/team",
          icon: Briefcase,
          state: x.teamEntered ? "done" : "todo",
        },
        { key: "data", label: "Tally data", to: "data", icon: Database, state: snapState },
      ],
    },
    {
      key: "books",
      label: "Books",
      items: [
        stageItem("tb", "Trial balance", "books/tb", Scale, ["m4.trial_balance"]),
        { key: "ledgers", label: "Ledgers", to: "books/ledgers", icon: BookOpen, state: explorerState },
        { key: "daybook", label: "Day book", to: "books/daybook", icon: CalendarDays, state: explorerState },
        stageItem("stock", "Stock", "books/stock", Package, ["m4.inventory"]),
      ],
    },
    {
      key: "classification",
      label: "Classification",
      items: [{ key: "mapping", label: "Ledger mapping", to: "mapping", icon: Layers, state: mappingState }],
    },
    {
      key: "procedures",
      label: "Procedures",
      items: [
        stageItem("opening", "Opening balances", "procedures/opening", ListChecks, ["m4.opening_balances"]),
        stageItem("parties", "Parties and ageing", "procedures/parties", Users, ["m4.party_balances"]),
        stageItem("cash", "Cash", "procedures/cash", Wallet, ["m6.scrutiny"]),
        stageItem("scrutiny", "Transaction scrutiny", "procedures/scrutiny", Search, ["m6.scrutiny"]),
        stageItem("jet", "Journal entry testing", "procedures/jet", Boxes, ["m7.jet"]),
      ],
    },
    {
      key: "statements",
      label: "Statements",
      items: [
        stageItem("bs", "Balance sheet", "statements/bs", FileBarChart, ["m8.statements"]),
        stageItem("pl", "Profit and loss", "statements/pl", FileBarChart, ["m8.statements"]),
        stageItem("notes", "Notes", "statements/notes", FileText, ["m8.statements"]),
        stageItem("adjustments", "Adjustments", "statements/adjustments", Coins, ["m8.statements"]),
      ],
    },
    {
      key: "tax",
      label: "Tax",
      items: [
        stageItem("gst", "GST", "tax/gst", Receipt, ["m9.gst"]),
        stageItem("tds", "TDS", "tax/tds", Receipt, ["m10.tds", "m10.credits"]),
        stageItem("form3cd", "Form 3CD", "tax/form3cd", FileCheck2, ["m11.form3cd"]),
      ],
    },
    {
      key: "close",
      label: "Close",
      items: [
        {
          key: "findings",
          label: "Findings",
          to: "findings",
          icon: Flag,
          state: findingsState,
          badge: openFindings || undefined,
        },
        {
          key: "review",
          label: "Review",
          to: "review",
          icon: ClipboardCheck,
          state: reviewState,
          badge: x.review?.notes.open || undefined,
        },
        { key: "exports", label: "Exports", to: "exports", icon: FileSpreadsheet, state: exportsState },
      ],
    },
  ];
  if (x.aiEnabled)
    phases.push({
      key: "assistant",
      label: "Assistant",
      items: [
        { key: "suggestions", label: "Suggestions", to: "assistant/suggestions", icon: Inbox, state: "todo" },
        { key: "ask", label: "Ask your books", to: "assistant/ask", icon: MessageSquareText, state: "todo" },
      ],
    });
  return phases;
}

export function phaseProgress(p: RailPhase): { done: number; total: number } {
  return { done: p.items.filter((i) => i.state === "done").length, total: p.items.length };
}
