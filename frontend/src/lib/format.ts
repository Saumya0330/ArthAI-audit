/**
 * Display formatting (FRONTEND_PLAN §4.4). Money is ALWAYS a decimal string from the API and is
 * formatted by string manipulation only — never through Number() — so values beyond 2^53 and
 * paise are exact.
 */
import { format as fmtDate, parseISO, isValid } from "date-fns";

const MONEY_RE = /^([+-])?(\d+)(?:\.(\d+))?$/;

/** Indian digit grouping of an integer string: 1234567 -> 12,34,567. */
export function groupIndian(intPart: string): string {
  const s = intPart.replace(/^0+(?=\d)/, "");
  if (s.length <= 3) return s;
  const last3 = s.slice(-3);
  let rest = s.slice(0, -3);
  const groups: string[] = [];
  while (rest.length > 2) {
    groups.unshift(rest.slice(-2));
    rest = rest.slice(0, -2);
  }
  if (rest) groups.unshift(rest);
  return `${groups.join(",")},${last3}`;
}

export interface MoneyParts {
  negative: boolean;
  zero: boolean;
  int: string;
  frac: string;
}

/** Parse a decimal string into parts; returns null for anything that is not a plain decimal. */
export function moneyParts(value: string | null | undefined, decimals = 2): MoneyParts | null {
  if (value === null || value === undefined) return null;
  const v = String(value).trim().replace(/,/g, "");
  const m = MONEY_RE.exec(v);
  if (!m) return null;
  const [, sign, int, fracRaw = ""] = m;
  // Display keeps the API's precision; pad to `decimals`, never round (the API already rounded).
  const frac = fracRaw.length >= decimals ? fracRaw : fracRaw.padEnd(decimals, "0");
  const zero = /^0*$/.test(int) && /^0*$/.test(frac);
  return { negative: sign === "-" && !zero, zero, int: groupIndian(int), frac };
}

export interface MoneyOptions {
  /** Prefix ₹ (KPI / summary contexts only, never table cells). */
  symbol?: boolean;
  /** Show negatives as (1,234.00) — only where the API returns signed nets. */
  parens?: boolean;
  /** Text for zero (default "0.00"); tables pass "–". */
  zero?: string;
  decimals?: number;
}

export function formatMoney(value: string | null | undefined, opts: MoneyOptions = {}): string {
  const p = moneyParts(value, opts.decimals ?? 2);
  if (!p) return value === null || value === undefined || value === "" ? "–" : String(value);
  if (p.zero && opts.zero !== undefined) return opts.zero;
  const body = `${opts.symbol ? "₹" : ""}${p.int}${p.frac ? `.${p.frac}` : ""}`;
  if (!p.negative) return body;
  return opts.parens ? `(${body})` : `-${body}`;
}

/** "12.5000" -> "12.5%", "10" -> "10%". */
export function formatPct(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "–";
  const s = String(value).trim();
  if (!/^-?\d+(\.\d+)?$/.test(s)) return s;
  const [i, f = ""] = s.split(".");
  const frac = f.replace(/0+$/, "");
  return `${i}${frac ? `.${frac}` : ""}%`;
}

function toDate(value: string | Date | null | undefined): Date | null {
  if (!value) return null;
  const d = value instanceof Date ? value : parseISO(value);
  return isValid(d) ? d : null;
}

/** 12 Jun 2025 */
export function formatDate(value: string | null | undefined): string {
  const d = toDate(value);
  return d ? fmtDate(d, "d MMM yyyy") : "–";
}

/** 12 Jun 2025, 14:05 (local time) */
export function formatDateTime(value: string | null | undefined): string {
  const d = toDate(value);
  return d ? fmtDate(d, "d MMM yyyy, HH:mm") : "–";
}

/** "2025-04" -> "Apr 2025" */
export function formatMonth(value: string | null | undefined): string {
  if (!value) return "–";
  const d = toDate(`${value}-01`);
  return d ? fmtDate(d, "MMM yyyy") : value;
}

export function formatFy(label: string | null | undefined): string {
  return label ? `FY ${label}` : "FY –";
}

export function formatAy(label: string | null | undefined): string {
  return label ? `AY ${label}` : "AY –";
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "–";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let v = bytes / 1024;
  let u = 0;
  while (v >= 1024 && u < units.length - 1) {
    v /= 1024;
    u += 1;
  }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${units[u]}`;
}

/** Integer counts with Indian grouping (numbers are safe for counts). */
export function formatCount(n: number | null | undefined): string {
  if (n === null || n === undefined) return "–";
  return n < 0 ? `-${groupIndian(String(-n))}` : groupIndian(String(n));
}

/** snake_case / SCREAMING / kebab -> "Sentence case words". */
export function humanize(raw: string | null | undefined): string {
  if (!raw) return "–";
  const s = String(raw).replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim().toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Local part of an e-mail, for greetings. */
export function emailName(email: string | null | undefined): string {
  if (!email) return "";
  const local = email.split("@")[0] ?? "";
  const first = local.split(/[._-]/)[0] ?? local;
  return first.charAt(0).toUpperCase() + first.slice(1);
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${formatCount(n)} ${n === 1 ? one : many}`;
}

/** Clause labels in URLs: 21(d) <-> 21%28d%29 */
export const encodeClause = (c: string) => encodeURIComponent(c).replace(/\(/g, "%28").replace(/\)/g, "%29");
