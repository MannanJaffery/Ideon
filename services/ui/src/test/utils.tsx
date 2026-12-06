import * as React from "react";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient } from "@tanstack/react-query";
import { vi } from "vitest";
import { AppProviders } from "../App";
import { AppRoutes } from "../routes";
import { tokenStore } from "../api";

export interface MockReq {
  method: string;
  path: string;
  search: string;
  body: any;
  headers: Record<string, string>;
}
export type MockHandler = (req: MockReq) => unknown;
export class MockResponse {
  constructor(
    public status: number,
    public body: unknown,
  ) {}
}
export const httpError = (status: number, detail: unknown) => new MockResponse(status, { detail });

/** Stubs global fetch with route handlers keyed as "METHOD /path". Unknown routes return 404. */
export function mockFetch(routes: Record<string, MockHandler | unknown>) {
  const calls: MockReq[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === "string" ? input : input.toString(), "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    const req: MockReq = {
      method,
      path: url.pathname.replace(/^\/api/, ""),
      search: url.search,
      body,
      headers: (init?.headers ?? {}) as Record<string, string>,
    };
    calls.push(req);
    const h = routes[`${method} ${req.path}`] ?? routes[`${method} ${req.path}${req.search}`];
    let out: unknown;
    if (h === undefined) out = new MockResponse(404, { detail: `no mock for ${method} ${req.path}` });
    else out = typeof h === "function" ? await (h as MockHandler)(req) : h;
    const status = out instanceof MockResponse ? out.status : 200;
    const payload = out instanceof MockResponse ? out.body : out;
    return new Response(payload === undefined ? null : JSON.stringify(payload), {
      status,
      headers: { "content-type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls, find: (method: string, path: string) => calls.filter((c) => c.method === method && c.path === path) };
}

export function renderApp(route = "/", opts: { token?: string | null } = {}) {
  if (opts.token !== undefined) tokenStore.set(opts.token);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  return render(
    <AppProviders client={client}>
      <MemoryRouter initialEntries={[route]}>
        <AppRoutes />
      </MemoryRouter>
    </AppProviders>,
  );
}

export function renderWithProviders(ui: React.ReactElement, route = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  return render(
    <AppProviders client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </AppProviders>,
  );
}
