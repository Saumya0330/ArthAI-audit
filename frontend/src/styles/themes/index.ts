/**
 * Theme preset registry. To add a preset: create `<id>.css` (light + dark variables) and
 * `fonts-<id>.ts`, import the css in globals.css, and add an entry here. No component changes.
 */
export interface ThemePreset {
  id: string;
  label: string;
  fonts: string[];
  /** Light-theme swatches shown in Settings → Appearance (preview only). */
  previewSwatches: string[];
  loadFonts: () => Promise<unknown>;
}

export const THEME_PRESETS: ThemePreset[] = [
  {
    id: "ledger-navy",
    label: "Ledger navy",
    fonts: ["Satoshi", "Source Serif 4"],
    previewSwatches: ["#0D1B2A", "#B71C1C", "#1E3A8A", "#E2E5E9", "#FAFAF8"],
    loadFonts: () => import("./fonts-ledger-navy"),
  },
];

export const DEFAULT_PRESET = (import.meta.env.VITE_THEME_PRESET as string | undefined) || "ledger-navy";

export function findPreset(id: string | null | undefined): ThemePreset {
  return (
    THEME_PRESETS.find((p) => p.id === id) ?? THEME_PRESETS.find((p) => p.id === DEFAULT_PRESET) ?? THEME_PRESETS[0]
  );
}
