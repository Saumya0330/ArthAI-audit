/** Session store (localStorage `arthai.session`) — a tiny external store for useSyncExternalStore. */
import { useSyncExternalStore } from "react";

export interface Session {
  userId: string;
  email: string;
  role: string;
  firmId: string;
  firmName: string;
}

const KEY = "arthai.session";
const RECENT_KEY = "arthai.recentUsers";
const listeners = new Set<() => void>();

function read(): Session | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}

let current: Session | null = read();

function emit() {
  listeners.forEach((l) => l());
}

export function getSession(): Session | null {
  return current;
}

export function setSession(s: Session | null) {
  current = s;
  try {
    if (s) {
      localStorage.setItem(KEY, JSON.stringify(s));
      const recent = getRecentUsers().filter((r) => r.email.toLowerCase() !== s.email.toLowerCase());
      recent.unshift({ email: s.email, firmName: s.firmName });
      localStorage.setItem(RECENT_KEY, JSON.stringify(recent.slice(0, 5)));
    } else {
      localStorage.removeItem(KEY);
    }
  } catch {
    /* storage unavailable: session lives in memory only */
  }
  emit();
}

export function getRecentUsers(): { email: string; firmName: string }[] {
  try {
    return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]") as { email: string; firmName: string }[];
  } catch {
    return [];
  }
}

export function useSession(): Session | null {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => current,
  );
}
