/** `?voucher=<id>` drawer: header, lines, bills, inventory, flags, raw Tally payload. */
import * as React from "react";
import { Link } from "react-router-dom";
import { Code2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/overlay";
import { Skeleton } from "@/components/ui/misc";
import { Chip, DateText, DrCr } from "@/components/data/display";
import { JsonViewer } from "@/components/data/KeyValue";
import { ErrorPanel } from "@/components/feedback/feedback";
import { formatMoney, humanize } from "@/lib/format";
import { useOverlayParam } from "@/lib/hooks";
import { useSourceRecord, useVoucher } from "@/features/books/api";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-body font-medium text-ink">{title}</h3>
      {children}
    </section>
  );
}

export function VoucherDrawer({ engagementId }: { engagementId: string }) {
  const [voucherId, , close] = useOverlayParam("voucher");
  const q = useVoucher(engagementId, voucherId);
  const [raw, setRaw] = React.useState(false);
  const src = useSourceRecord(engagementId, raw ? (q.data?.source_record_id ?? null) : null);
  React.useEffect(() => setRaw(false), [voucherId]);
  const v = q.data;

  return (
    <Drawer
      open={!!voucherId}
      onOpenChange={(o) => !o && close()}
      title={v ? `${v.voucher_type} ${v.number ?? ""}`.trim() : "Voucher"}
      subtitle={v ? <DateText value={v.date} /> : undefined}
      actions={
        v?.source_record_id ? (
          <Button size="sm" variant="subtle" onClick={() => setRaw((r) => !r)}>
            <Code2 /> {raw ? "Hide raw" : "View raw"}
          </Button>
        ) : null
      }
    >
      {q.error ? (
        <ErrorPanel error={q.error} onRetry={() => void q.refetch()} />
      ) : !v ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-5 w-2/3" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : raw ? (
        src.data ? (
          <JsonViewer data={src.data} />
        ) : (
          <Skeleton className="h-64 w-full" />
        )
      ) : (
        <div className="flex flex-col gap-6">
          <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-1 text-body">
            {v.party && (
              <>
                <dt className="text-muted">Party</dt>
                <dd className="text-ink">{v.party}</dd>
              </>
            )}
            <dt className="text-muted">Narration</dt>
            <dd className="text-ink">{v.narration || <span className="text-muted">None</span>}</dd>
            {v.reference && (
              <>
                <dt className="text-muted">Reference</dt>
                <dd className="text-ink">{v.reference}</dd>
              </>
            )}
            <dt className="text-muted">Entered by</dt>
            <dd className="text-ink">{v.entered_by ?? "–"}</dd>
            {v.altered_by && (
              <>
                <dt className="text-muted">Altered by</dt>
                <dd className="text-ink">{v.altered_by}</dd>
              </>
            )}
            <dt className="text-muted">Alter ID</dt>
            <dd className="tabular text-ink">{v.alter_id ?? "–"}</dd>
          </dl>
          {v.flags.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {v.flags.map((f) => (
                <Chip key={f} tone="warn">
                  {humanize(f)}
                </Chip>
              ))}
            </div>
          )}
          <Section title="Ledger lines">
            <div className="overflow-x-auto rounded-panel border border-rule">
              <table className="w-full text-table">
                <caption className="sr-only">Ledger lines</caption>
                <thead className="bg-sunk text-meta text-muted">
                  <tr>
                    <th className="h-8 px-3 text-left font-medium">Ledger</th>
                    <th className="px-3 text-right font-medium">Dr</th>
                    <th className="px-3 text-right font-medium">Cr</th>
                  </tr>
                </thead>
                <tbody>
                  {v.lines.map((l) => (
                    <tr key={l.line_no} className="h-row border-t border-rule">
                      <td className="px-3">
                        <Link
                          to={`/e/${engagementId}/books/ledgers/${l.ledger_id}`}
                          onClick={close}
                          className="text-ink hover:underline"
                        >
                          {l.ledger}
                        </Link>
                        {l.is_party_line && <span className="ml-2 text-meta text-muted">party</span>}
                        {l.cost_centre && <span className="ml-2 text-meta text-muted">{l.cost_centre}</span>}
                      </td>
                      <DrCr debit={l.debit} credit={l.credit} />
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
          {v.bill_allocations.length > 0 && (
            <Section title="Bill allocations">
              <ul className="divide-y divide-rule rounded-panel border border-rule">
                {v.bill_allocations.map((b, i) => (
                  <li key={i} className="flex items-center justify-between gap-3 px-3 py-1.5 text-table">
                    <span className="text-ink">
                      {b.bill_name} <span className="text-meta text-muted">{humanize(b.bill_type)}</span>
                    </span>
                    <span className="tabular text-ink">{formatMoney(b.amount)}</span>
                  </li>
                ))}
              </ul>
            </Section>
          )}
          {v.inventory_lines.length > 0 && (
            <Section title="Inventory">
              <div className="overflow-x-auto rounded-panel border border-rule">
                <table className="w-full text-table">
                  <caption className="sr-only">Inventory lines</caption>
                  <thead className="bg-sunk text-meta text-muted">
                    <tr>
                      <th className="h-8 px-3 text-left font-medium">Item</th>
                      <th className="px-3 text-right font-medium">Qty</th>
                      <th className="px-3 text-right font-medium">Rate</th>
                      <th className="px-3 text-right font-medium">Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v.inventory_lines.map((l) => (
                      <tr key={l.line_no} className="h-row border-t border-rule">
                        <td className="px-3 text-ink">
                          {l.item}
                          {l.godown && <span className="ml-2 text-meta text-muted">{l.godown}</span>}
                        </td>
                        <td className="num px-3">{l.qty}</td>
                        <td className="num px-3">{l.rate}</td>
                        <td className="num px-3">{formatMoney(l.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
          )}
          {v.tally_guid && <p className="break-all text-meta text-muted">Tally GUID {v.tally_guid}</p>}
        </div>
      )}
    </Drawer>
  );
}
