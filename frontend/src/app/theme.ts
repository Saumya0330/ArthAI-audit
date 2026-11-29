/**
 * Appearance (FRONTEND_PLAN §4.2a): preset, theme (system/light/dark) and table density, stored
 * per browser in localStorage `arthai.appearance`. Changing any of them only flips attributes on
 * <html>; no component reads colours directly.
 */
import { useSyncExternalStore } from "react";
import { DEFAULT_PRESET, findPreset } from "@/styles/themes";

export type ThemeMode = "system" | "light" | "dark";
export type Density = "compact" | "comfortable";
export interface Appearance {
  preset: string;
  theme: ThemeMode;
  density: Density;
}

const KEY = "arthai.appearance";
const listeners = new Set<() => void>();

function load(): Appearance {
  let stored: Partial<Appearance> = {};
  try {
    stored = JSON.parse(localStorage.getItem(KEY) || "{}") as Partial<Appearance>;
  } catch {
    stored = {};
  }
  return {
    preset: findPreset(stored.preset ?? DEFAULT_PRESET).id,
    theme: stored.theme === "light" || stored.theme === "dark" ? stored.theme : "system",
    density: stored.density === "comfortable" ? "comfortable" : "compact",
  };
}

let current = load();

export function applyAppearance(a: Appearance = current) {
  const root = document.documentElement;
  root.setAttribute("data-preset", a.preset);
  if (a.theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", a.theme);
  root.setAttribute("data-density", a.density);
  void findPreset(a.preset).loadFonts();
}

export function setAppearance(patch: Partial<Appearance>) {
  current = { ...current, ...patch };
  try {
    localStorage.setItem(KEY, JSON.stringify(current));
  } catch {
    /* ignore */
  }
  applyAppearance(current);
  listeners.forEach((l) => l());
}

export function useAppearance(): Appearance {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => current,
  );
}

/** The theme actually showing (resolves "system"). */
export function resolvedTheme(): "light" | "dark" {
  if (current.theme !== "system") return current.theme;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Read a token as a CSS colour (for charts, which cannot use classes). */
export function tokenColor(name: string, alpha = 1): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
  return v ? `rgb(${v} / ${alpha})` : "currentColor";
}
