/** Ctrl/Cmd+K command palette: jump to a client, engagement, page or ledger (FRONTEND_PLAN §4.6). */
import * as React from "react";
import { Command } from "cmdk";
import { useMatch, useNavigate } from "react-router-dom";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Briefcase, Building2, FileText, BookOpen } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import type { Client, EngagementListItem, Page, TbLine } from "@/api/types";
import { useDebounced } from "@/lib/hooks";
import { formatFy } from "@/lib/format";
import { ENGAGEMENT_PAGES, FIRM_PAGES } from "./pages";

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const match = useMatch("/e/:engagementId/*");
  const engagementId = match?.params.engagementId;
  const [text, setText] = React.useState("");
  const q = useDebounced(text.trim(), 250);

  const engagements = useQuery({
    queryKey: ["palette", "engagements", q],
    queryFn: () =>
      unwrap<Page<EngagementListItem>>(api.GET("/api/v1/engagements", { params: { query: { search: q, limit: 6 } } })),
    enabled: open,
  });
  const clients = useQuery({
    queryKey: ["palette", "clients", q],
    queryFn: () => unwrap<Page<Client>>(api.GET("/api/v1/clients", { params: { query: { search: q, limit: 6 } } })),
    enabled: open && q.length > 0,
  });
  const ledgers = useQuery({
    queryKey: ["palette", "ledgers", engagementId, q],
    queryFn: () =>
      unwrap<Page<TbLine>>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/ledgers", {
          params: { path: { engagement_id: engagementId! }, query: { search: q, limit: 8 } },
        }),
      ),
    enabled: open && !!engagementId && q.length > 1,
    retry: false,
  });

  const go = (to: string) => {
    onOpenChange(false);
    setText("");
    navigate(to);
  };

  const item =
    "flex cursor-pointer items-center gap-2 rounded-input px-2 py-1.5 text-body text-ink data-[selected=true]:bg-sunk [&_svg]:h-4 [&_svg]:w-4 [&_svg]:text-muted";
  const group =
    "px-1 py-1 [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-meta [&_[cmdk-group-heading]]:text-muted";

  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-ink/30" />
        <DialogPrimitive.Content className="fixed left-1/2 top-[12vh] z-50 w-[min(640px,calc(100vw-2rem))] -translate-x-1/2 overflow-hidden rounded-dialog border border-rule bg-surface shadow-overlay">
          <DialogPrimitive.Title className="sr-only">Jump to</DialogPrimitive.Title>
          <DialogPrimitive.Description className="sr-only">
            Search clients, engagements, pages and ledgers
          </DialogPrimitive.Description>
          <Command shouldFilter={false} label="Jump to">
            <Command.Input
              value={text}
              onValueChange={setText}
              placeholder={
                engagementId ? "Search pages, ledgers, clients, engagements" : "Search clients, engagements, pages"
              }
              className="h-12 w-full border-b border-rule bg-transparent px-4 text-lead text-ink outline-none placeholder:text-muted"
            />
            <Command.List className="max-h-[60vh] overflow-y-auto p-1">
              <Command.Empty className="px-3 py-6 text-body text-muted">No matches.</Command.Empty>
              {engagementId && (
                <Command.Group heading="This engagement" className={group}>
                  {ENGAGEMENT_PAGES.filter((p) => !q || p.label.toLowerCase().includes(q.toLowerCase())).map((p) => (
                    <Command.Item
                      key={p.path}
                      value={`page-${p.path}`}
                      onSelect={() => go(`/e/${engagementId}/${p.path}`)}
                      className={item}
                    >
                      <FileText /> {p.label}
                      <span className="ml-auto text-meta text-muted">{p.group}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
              )}
              {ledgers.data?.items.length ? (
                <Command.Group heading="Ledgers" className={group}>
                  {ledgers.data.items.map((l) => (
                    <Command.Item
                      key={l.ledger_id}
                      value={`ledger-${l.ledger_id}`}
                      onSelect={() => go(`/e/${engagementId}/books/ledgers/${l.ledger_id}`)}
                      className={item}
                    >
                      <BookOpen /> {l.ledger_name}
                      <span className="ml-auto truncate text-meta text-muted">{l.group_name ?? l.group_path}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
              ) : null}
              {engagements.data?.items.length ? (
                <Command.Group heading="Engagements" className={group}>
                  {engagements.data.items.map((e) => (
                    <Command.Item key={e.id} value={`eng-${e.id}`} onSelect={() => go(`/e/${e.id}`)} className={item}>
                      <Briefcase /> {e.client_name}
                      <span className="ml-auto text-meta text-muted">{formatFy(e.fy_label)}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
              ) : null}
              {clients.data?.items.length ? (
                <Command.Group heading="Clients" className={group}>
                  {clients.data.items.map((c) => (
                    <Command.Item
                      key={c.id}
                      value={`client-${c.id}`}
                      onSelect={() => go(`/clients/${c.id}`)}
                      className={item}
                    >
                      <Building2 /> {c.name}
                      <span className="ids ml-auto text-meta text-muted">{c.pan}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
              ) : null}
              <Command.Group heading="Go to" className={group}>
                {FIRM_PAGES.filter((p) => !q || p.label.toLowerCase().includes(q.toLowerCase())).map((p) => (
                  <Command.Item key={p.path} value={`firm-${p.path}`} onSelect={() => go(p.path)} className={item}>
                    <FileText /> {p.label}
                  </Command.Item>
                ))}
              </Command.Group>
            </Command.List>
          </Command>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
