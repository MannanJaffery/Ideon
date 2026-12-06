import { getApiBaseUrl } from "../lib/config";

const TOKEN_KEY = "ideon.token";
let memoryToken: string | null = null;

/** Token persistence, tolerant of blocked storage. */
export const tokenStore = {
  get(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY) ?? memoryToken;
    } catch {
      return memoryToken;
    }
  },
  set(token: string | null) {
    memoryToken = token;
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token);
      else localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* storage unavailable: in-memory only */
    }
  },
};

export type ApiErrorKind = "network" | "unauthorized" | "conflict" | "validation" | "not_found" | "server" | "http";

function kindFromStatus(status: number): ApiErrorKind {
  if (status === 0) return "network";
  if (status === 401) return "unauthorized";
  if (status === 404) return "not_found";
  if (status === 409) return "conflict";
  if (status === 400 || status === 422) return "validation";
  if (status >= 500) return "server";
  return "http";
}

export class ApiError extends Error {
  readonly status: number;
  readonly kind: ApiErrorKind;
  readonly detail: unknown;
  constructor(status: number, message: string, detail?: unknown, kind?: ApiErrorKind) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.kind = kind ?? kindFromStatus(status);
  }
}

export function detailToMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((d) => {
        if (typeof d === "string") return d;
        if (d && typeof d === "object") {
          const o = d as { msg?: string; loc?: unknown[] };
          const loc = Array.isArray(o.loc) ? o.loc.filter((l) => l !== "body").join(".") : "";
          return o.msg ? (loc ? `${loc}: ${o.msg}` : o.msg) : JSON.stringify(d);
        }
        return String(d);
      })
      .filter(Boolean);
    if (parts.length) return parts.join("; ");
  }
  return fallback;
}

export function errorMessage(err: unknown, fallback = "Something went wrong. Please try again."): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  /** Attach the bearer token (default true). A 401 on an authed call triggers the unauthorized handler. */
  auth?: boolean;
  token?: string | null;
  signal?: AbortSignal;
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, auth = true, signal } = opts;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const token = opts.token ?? (auth ? tokenStore.get() : null);
  if (token) headers.Authorization = `Bearer ${token}`;

  let resp: Response;
  try {
    resp = await fetch(`${getApiBaseUrl()}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (e) {
    if ((e as Error)?.name === "AbortError") throw e;
    throw new ApiError(0, "Cannot reach the Ideon API. Check your connection and try again.", e, "network");
  }

  if (!resp.ok) {
    let detail: unknown;
    let text = "";
    try {
      text = await resp.text();
      const parsed = text ? (JSON.parse(text) as { detail?: unknown }) : undefined;
      detail = parsed && typeof parsed === "object" && "detail" in parsed ? parsed.detail : text || undefined;
    } catch {
      detail = text || undefined;
    }
    const fallback =
      resp.status === 401
        ? "Your session has expired or the credentials are invalid."
        : resp.status >= 500
          ? "The server hit an error. Please try again in a moment."
          : `Request failed (HTTP ${resp.status}).`;
    const err = new ApiError(resp.status, detailToMessage(detail, fallback), detail);
    if (resp.status === 401 && auth && opts.token === undefined && onUnauthorized) onUnauthorized();
    throw err;
  }

  if (resp.status === 204) return undefined as T;
  const text = await resp.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    return text as unknown as T;
  }
}
