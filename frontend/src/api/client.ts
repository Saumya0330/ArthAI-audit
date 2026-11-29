/**
 * The one HTTP client (FRONTEND_PLAN §6.1). openapi-fetch gives compile-time checking of every
 * path against the generated schema; response payloads are typed from the contract in
 * `types.ts` (the backend's OpenAPI declares most responses as free-form objects, see
 * frontend/CONTRACT_NOTES.md). All identity-header logic lives in `authHeaders()` so a bearer
 * token can replace it in one place.
 */
import createClient, { type Middleware } from "openapi-fetch";
import type { paths } from "./schema";
import { ApiError, normaliseError } from "./errors";
import { getSession, setSession } from "@/features/auth/session";

export const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

export function authHeaders(): Record<string, string> {
  const s = getSession();
  return s ? { "X-User-Id": s.userId } : {};
}

type GlobalErrorHandler = (err: ApiError) => void;
let onGlobalError: GlobalErrorHandler = () => {};
export function setGlobalErrorHandler(fn: GlobalErrorHandler) {
  onGlobalError = fn;
}

/** Called for every failed request: 401 / bad identity header -> sign out. */
export function handleAuthFailure(err: ApiError) {
  const badHeader = err.status === 400 && /X-User-Id|X-Firm-Id/.test(err.detail);
  if (err.status === 401 || badHeader) {
    setSession(null);
    const here = window.location.pathname + window.location.search;
    if (!window.location.pathname.startsWith("/login")) {
      window.location.assign(`/login?next=${encodeURIComponent(here)}`);
    }
  }
}

const identity: Middleware = {
  async onRequest({ request }) {
    for (const [k, v] of Object.entries(authHeaders())) request.headers.set(k, v);
    return request;
  },
};

export const api = createClient<paths>({ baseUrl: API_BASE });
api.use(identity);

interface FetchResult {
  data?: unknown;
  error?: unknown;
  response: Response;
}

/** Await an openapi-fetch call; throw a normalised ApiError or return the payload as `T`. */
export async function unwrap<T>(call: Promise<FetchResult>): Promise<T> {
  let result: FetchResult;
  try {
    result = await call;
  } catch (e) {
    const err = new ApiError(0, "You appear to be offline. Check the connection and try again.", [], undefined, e);
    onGlobalError(err);
    throw err;
  }
  if (!result.response.ok) {
    const err = normaliseError(result.response.status, result.error);
    handleAuthFailure(err);
    onGlobalError(err);
    throw err;
  }
  return result.data as T;
}

/** Plain fetch for the few calls that need a raw Response (downloads, multipart). */
export async function rawFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  for (const [k, v] of Object.entries(authHeaders())) headers.set(k, v);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch (e) {
    const err = new ApiError(0, "You appear to be offline. Check the connection and try again.", [], undefined, e);
    onGlobalError(err);
    throw err;
  }
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = await res.clone().json();
    } catch {
      body = await res.text().catch(() => null);
    }
    const err = normaliseError(res.status, body);
    handleAuthFailure(err);
    onGlobalError(err);
    throw err;
  }
  return res;
}

export async function rawJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await rawFetch(path, init);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}
