/** FY helpers: Indian financial year April–March. */
export interface FyOption {
  label: string; // "2025-26"
  ay: string; // "2026-27"
  start: string;
  end: string;
}

export function fyFromStartYear(y: number): FyOption {
  const two = (n: number) => String(n % 100).padStart(2, "0");
  return { label: `${y}-${two(y + 1)}`, ay: `${y + 1}-${two(y + 2)}`, start: `${y}-04-01`, end: `${y + 1}-03-31` };
}

/** Current FY and the previous 3 (FRONTEND_PLAN §7.2 step 4). */
export function fyOptions(today = new Date()): FyOption[] {
  const y = today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
  return [0, 1, 2, 3].map((d) => fyFromStartYear(y - d));
}

export const DEFAULT_FY = "2025-26";

/** FY 2026-27 onwards falls under the Income-tax Act 2025 (KNOWN_LIMITATIONS C1: not auditable yet). */
export const isUnsupportedFy = (label: string) => Number(label.slice(0, 4)) >= 2026;
