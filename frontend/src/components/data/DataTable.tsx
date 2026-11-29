/**
 * DataTable (FRONTEND_PLAN §4.5): server paging {items,total,limit,offset} or cursor paging
 * ("Load more" + infinite scroll), server sort, sticky header, virtualization above 200 rows,
 * row click / j-k-Enter keyboard, column visibility, density toggle, selection, CSV slot and
 * built-in loading / empty / error states.
 */
import * as React from "react";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
  type RowData,
  type VisibilityState,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Columns3, Rows3 } from "lucide-react";
import { cn } from "@/lib/utils";
import { formatCount } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/form-controls";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
  Tooltip,
} from "@/components/ui/overlay";
import { Skeleton } from "@/components/ui/misc";
import { EmptyState, ErrorPanel } from "@/components/feedback/feedback";
import { setAppearance, useAppearance } from "@/app/theme";

declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData extends RowData, TValue> {
    align?: "left" | "right" | "center";
    /** Server sort key for this column (sent as `sort`). */
    sortKey?: string;
    className?: string;
    headerClassName?: string;
    /** Hide from the column-visibility menu (always shown). */
    fixed?: boolean;
  }
}

export interface ServerPaging {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
}
export interface CursorPaging {
  hasMore: boolean;
  loadMore: () => void;
  loadingMore?: boolean;
}

export interface DataTableProps<T> {
  columns: ColumnDef<T, unknown>[];
  data: T[] | undefined;
  caption: string;
  rowId?: (row: T, index: number) => string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  emptyTitle?: string;
  emptyBody?: React.ReactNode;
  emptyAction?: React.ReactNode;
  onRowClick?: (row: T) => void;
  paging?: ServerPaging;
  cursor?: CursorPaging;
  sort?: { value: string | undefined; onChange: (v: string) => void; descending?: boolean };
  selection?: { selected: Set<string>; onChange: (s: Set<string>) => void; isSelectable?: (row: T) => boolean };
  toolbar?: React.ReactNode;
  actions?: React.ReactNode;
  footer?: React.ReactNode;
  rowClassName?: (row: T) => string | undefined;
  maxHeight?: string;
  className?: string;
  hideToolbar?: boolean;
  activeRowId?: string | null;
}

const VIRTUAL_THRESHOLD = 200;

export function DataTable<T>({
  columns,
  data,
  caption,
  rowId = (_r, i) => String(i),
  loading,
  error,
  onRetry,
  emptyTitle = "Nothing to show",
  emptyBody,
  emptyAction,
  onRowClick,
  paging,
  cursor,
  sort,
  selection,
  toolbar,
  actions,
  footer,
  rowClassName,
  maxHeight = "calc(100dvh - 260px)",
  className,
  hideToolbar,
  activeRowId,
}: DataTableProps<T>) {
  const { density } = useAppearance();
  const [visibility, setVisibility] = React.useState<VisibilityState>({});
  const [focusIndex, setFocusIndex] = React.useState(-1);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const sentinelRef = React.useRef<HTMLDivElement>(null);

  const allColumns = React.useMemo<ColumnDef<T, unknown>[]>(() => {
    if (!selection) return columns;
    const sel: ColumnDef<T, unknown> = {
      id: "__select",
      meta: { fixed: true, className: "w-8", headerClassName: "w-8" },
      header: ({ table }) => {
        const rows = table.getRowModel().rows.filter((r) => selection.isSelectable?.(r.original) ?? true);
        const ids = rows.map((r) => r.id);
        const all = ids.length > 0 && ids.every((id) => selection.selected.has(id));
        const some = ids.some((id) => selection.selected.has(id));
        return (
          <Checkbox
            aria-label="Select all rows"
            checked={all ? true : some ? "indeterminate" : false}
            onCheckedChange={(v) => {
              const next = new Set(selection.selected);
              ids.forEach((id) => (v ? next.add(id) : next.delete(id)));
              selection.onChange(next);
            }}
          />
        );
      },
      cell: ({ row }) =>
        selection.isSelectable?.(row.original) === false ? null : (
          <Checkbox
            aria-label="Select row"
            checked={selection.selected.has(row.id)}
            onClick={(e) => e.stopPropagation()}
            onCheckedChange={(v) => {
              const next = new Set(selection.selected);
              if (v) next.add(row.id);
              else next.delete(row.id);
              selection.onChange(next);
            }}
          />
        ),
    };
    return [sel, ...columns];
  }, [columns, selection]);

  const table = useReactTable({
    data: data ?? [],
    columns: allColumns,
    getRowId: rowId,
    getCoreRowModel: getCoreRowModel(),
    state: { columnVisibility: visibility },
    onColumnVisibilityChange: setVisibility,
    manualSorting: true,
    manualPagination: true,
  });

  const rows = table.getRowModel().rows;
  const virtual = rows.length > VIRTUAL_THRESHOLD;
  const rowHeight = density === "comfortable" ? 44 : 36;
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => rowHeight,
    overscan: 12,
    enabled: virtual,
  });

  // Infinite scroll for cursor paging.
  React.useEffect(() => {
    if (!cursor?.hasMore || !sentinelRef.current) return;
    const el = sentinelRef.current;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting) && !cursor.loadingMore) cursor.loadMore();
      },
      { root: scrollRef.current, rootMargin: "200px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [cursor]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!rows.length) return;
    if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
    if (e.key === "j" || e.key === "ArrowDown") {
      e.preventDefault();
      setFocusIndex((i) => Math.min(rows.length - 1, i + 1));
    } else if (e.key === "k" || e.key === "ArrowUp") {
      e.preventDefault();
      setFocusIndex((i) => Math.max(0, i - 1));
    } else if (e.key === "Enter" && focusIndex >= 0 && onRowClick) {
      e.preventDefault();
      onRowClick(rows[focusIndex].original);
    }
  };

  React.useEffect(() => {
    if (focusIndex < 0) return;
    if (virtual) virtualizer.scrollToIndex(focusIndex);
    else
      scrollRef.current
        ?.querySelector<HTMLElement>(`[data-row-index="${focusIndex}"]`)
        ?.scrollIntoView({ block: "nearest" });
  }, [focusIndex, virtual, virtualizer]);

  const visibleCols = table.getVisibleLeafColumns().length;
  const toggleable = table
    .getAllLeafColumns()
    .filter((c) => !c.columnDef.meta?.fixed && typeof c.columnDef.header === "string");

  const items = virtual ? virtualizer.getVirtualItems() : null;
  const padTop = items && items.length ? items[0].start : 0;
  const padBottom = items && items.length ? virtualizer.getTotalSize() - items[items.length - 1].end : 0;
  const renderRows = items ? items.map((v) => rows[v.index]) : rows;

  if (error && !data?.length) return <ErrorPanel error={error} onRetry={onRetry} className={className} />;

  return (
    <div className={cn("flex min-w-0 flex-col gap-2", className)}>
      {!hideToolbar && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">{toolbar}</div>
          <div className="flex items-center gap-1">
            {actions}
            {toggleable.length > 3 && (
              <DropdownMenu>
                <Tooltip content="Columns">
                  <DropdownMenuTrigger asChild>
                    <Button variant="subtle" size="icon" aria-label="Choose columns">
                      <Columns3 />
                    </Button>
                  </DropdownMenuTrigger>
                </Tooltip>
                <DropdownMenuContent>
                  <DropdownMenuLabel>Show columns</DropdownMenuLabel>
                  {toggleable.map((c) => (
                    <DropdownMenuItem
                      key={c.id}
                      onSelect={(e) => {
                        e.preventDefault();
                        c.toggleVisibility();
                      }}
                    >
                      <Checkbox checked={c.getIsVisible()} aria-hidden tabIndex={-1} />
                      {String(c.columnDef.header)}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            )}
            <Tooltip content={density === "compact" ? "Comfortable rows" : "Compact rows"}>
              <Button
                variant="subtle"
                size="icon"
                aria-label="Toggle row density"
                onClick={() => setAppearance({ density: density === "compact" ? "comfortable" : "compact" })}
              >
                <Rows3 />
              </Button>
            </Tooltip>
          </div>
        </div>
      )}

      <div
        ref={scrollRef}
        tabIndex={0}
        onKeyDown={onKeyDown}
        className="relative overflow-auto rounded-panel border border-rule bg-surface focus-visible:outline-2"
        style={{ maxHeight }}
      >
        <table className="w-full border-collapse text-table">
          <caption className="sr-only">{caption}</caption>
          <thead className="sticky top-0 z-10 bg-sunk">
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const meta = h.column.columnDef.meta;
                  const sortKey = meta?.sortKey;
                  const active = sort && sortKey && sort.value === sortKey;
                  return (
                    <th
                      key={h.id}
                      scope="col"
                      className={cn(
                        "h-8 whitespace-nowrap border-b border-rule px-3 text-left text-meta font-medium text-muted",
                        meta?.align === "right" && "text-right",
                        meta?.align === "center" && "text-center",
                        meta?.headerClassName,
                      )}
                      aria-sort={active ? (sort?.descending === false ? "ascending" : "descending") : undefined}
                    >
                      {sortKey && sort ? (
                        <button
                          type="button"
                          className={cn("inline-flex items-center gap-1 hover:text-ink", active && "text-ink")}
                          onClick={() => sort.onChange(sortKey)}
                        >
                          {flexRender(h.column.columnDef.header, h.getContext())}
                          {active &&
                            (sort.descending === false ? (
                              <ArrowUp className="h-3 w-3" />
                            ) : (
                              <ArrowDown className="h-3 w-3" />
                            ))}
                        </button>
                      ) : h.isPlaceholder ? null : (
                        flexRender(h.column.columnDef.header, h.getContext())
                      )}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {loading && !data?.length ? (
              Array.from({ length: 6 }).map((_, i) => (
                <tr key={i} className="border-b border-rule last:border-0">
                  {Array.from({ length: visibleCols }).map((__, j) => (
                    <td key={j} className="h-row px-3">
                      <Skeleton className="h-3 w-full max-w-[10rem]" />
                    </td>
                  ))}
                </tr>
              ))
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={visibleCols} className="p-3">
                  <EmptyState title={emptyTitle} body={emptyBody} action={emptyAction} compact className="border-0" />
                </td>
              </tr>
            ) : (
              <>
                {padTop > 0 && (
                  <tr aria-hidden>
                    <td colSpan={visibleCols} style={{ height: padTop }} />
                  </tr>
                )}
                {renderRows.map((row) => {
                  const idx = row.index;
                  const focused = idx === focusIndex;
                  const active = activeRowId !== undefined && activeRowId === row.id;
                  return (
                    <tr
                      key={row.id}
                      data-row-index={idx}
                      onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                      className={cn(
                        "h-row border-b border-rule last:border-0",
                        onRowClick && "cursor-pointer hover:bg-sunk/60",
                        (focused || active) && "bg-ink-blue/5",
                        selection?.selected.has(row.id) && "bg-ink-blue/5",
                        rowClassName?.(row.original),
                      )}
                    >
                      {row.getVisibleCells().map((cell) => {
                        const meta = cell.column.columnDef.meta;
                        return (
                          <td
                            key={cell.id}
                            className={cn(
                              "px-3 align-middle text-ink",
                              meta?.align === "right" && "num",
                              meta?.align === "center" && "text-center",
                              meta?.className,
                            )}
                          >
                            {flexRender(cell.column.columnDef.cell, cell.getContext())}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
                {padBottom > 0 && (
                  <tr aria-hidden>
                    <td colSpan={visibleCols} style={{ height: padBottom }} />
                  </tr>
                )}
              </>
            )}
          </tbody>
          {footer && rows.length > 0 && (
            <tfoot className="sticky bottom-0 border-t-2 border-ink/70 bg-surface font-medium">{footer}</tfoot>
          )}
        </table>
        {cursor?.hasMore && <div ref={sentinelRef} className="h-1" aria-hidden />}
      </div>

      {paging && paging.total > 0 && (
        <div className="flex items-center justify-between gap-2 text-meta text-muted">
          <span className="tabular">
            {formatCount(paging.offset + 1)}–{formatCount(Math.min(paging.offset + paging.limit, paging.total))} of{" "}
            {formatCount(paging.total)}
          </span>
          <div className="flex items-center gap-1">
            <Button
              size="sm"
              variant="subtle"
              disabled={paging.offset === 0}
              onClick={() => paging.onChange(Math.max(0, paging.offset - paging.limit))}
              aria-label="Previous page"
            >
              <ChevronLeft /> Previous
            </Button>
            <Button
              size="sm"
              variant="subtle"
              disabled={paging.offset + paging.limit >= paging.total}
              onClick={() => paging.onChange(paging.offset + paging.limit)}
              aria-label="Next page"
            >
              Next <ChevronRight />
            </Button>
          </div>
        </div>
      )}
      {cursor && (cursor.hasMore || cursor.loadingMore) && (
        <div className="flex justify-center">
          <Button size="sm" variant="subtle" onClick={cursor.loadMore} loading={cursor.loadingMore}>
            Load more
          </Button>
        </div>
      )}
    </div>
  );
}

/** A footer row aligned to the table columns. */
export function FooterRow({
  cells,
}: {
  cells: (React.ReactNode | { value: React.ReactNode; right?: boolean; span?: number })[];
}) {
  return (
    <tr className="h-row">
      {cells.map((c, i) => {
        if (c !== null && typeof c === "object" && "value" in (c as object)) {
          const cc = c as { value: React.ReactNode; right?: boolean; span?: number };
          return (
            <td key={i} colSpan={cc.span} className={cn("px-3 text-ink", cc.right && "num")}>
              {cc.value}
            </td>
          );
        }
        return (
          <td key={i} className="px-3 text-ink">
            {c as React.ReactNode}
          </td>
        );
      })}
    </tr>
  );
}
