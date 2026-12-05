import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { tokenStore } from "../api";
import { passwordStrength } from "../features/auth/AuthLayout";
import { httpError, mockFetch, renderApp } from "./utils";

const authedRoutes = {
  "GET /auth/me": { user_id: "u1", email: "ada@example.com" },
  "GET /system/status": { services: [], cache_hits: 0, cache_misses: 0 },
  "GET /profile": { skills: ["x"], hours_per_week: 8, weeks_available: 6, team_size: 1, compute: "laptop", goal: "portfolio", interests: [], profile_version: 2 },
  "GET /profile/weights": { goal: "portfolio", weights: {} },
};

describe("sign in page", () => {
  it("shows validation errors without calling the API", async () => {
    const m = mockFetch({});
    renderApp("/signin", { token: null });
    await userEvent.click(await screen.findByRole("button", { name: /^sign in$/i }));
    expect(await screen.findByText(/enter your email address/i)).toBeInTheDocument();
    expect(screen.getByText(/enter your password/i)).toBeInTheDocument();
    expect(m.find("POST", "/auth/login")).toHaveLength(0);
  });

  it("rejects a malformed email", async () => {
    mockFetch({});
    renderApp("/signin", { token: null });
    await userEvent.type(await screen.findByLabelText("Email"), "not-an-email");
    await userEvent.type(screen.getByLabelText("Password"), "whatever1");
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect(await screen.findByText(/valid email address/i)).toBeInTheDocument();
  });

  it("shows an inline error on 401 and keeps the user on the page", async () => {
    mockFetch({ "POST /auth/login": httpError(401, "Invalid credentials") });
    renderApp("/signin", { token: null });
    await userEvent.type(await screen.findByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrongpass1");
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/incorrect email or password/i);
    expect(tokenStore.get()).toBeNull();
  });

  it("signs in, persists the token and redirects to the app", async () => {
    mockFetch({ ...authedRoutes, "POST /auth/login": { user_id: "u1", access_token: "jwt-1", token_type: "bearer" } });
    renderApp("/signin", { token: null });
    await userEvent.type(await screen.findByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "correct-horse");
    await userEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect(await screen.findByRole("heading", { name: /discover ideas/i })).toBeInTheDocument();
    expect(tokenStore.get()).toBe("jwt-1");
  });

  it("toggles password visibility", async () => {
    mockFetch({});
    renderApp("/signin", { token: null });
    const pw = await screen.findByLabelText("Password");
    expect(pw).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: /show password/i }));
    expect(pw).toHaveAttribute("type", "text");
  });
});

describe("sign up page", () => {
  it("validates password length and confirmation", async () => {
    const m = mockFetch({});
    renderApp("/signup", { token: null });
    await userEvent.type(await screen.findByLabelText("Email"), "new@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.type(screen.getByLabelText("Confirm password"), "different");
    await userEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByText(/at least 8 characters/i)).toBeInTheDocument();
    expect(m.find("POST", "/auth/register")).toHaveLength(0);
  });

  it("flags mismatched passwords", async () => {
    mockFetch({});
    renderApp("/signup", { token: null });
    await userEvent.type(await screen.findByLabelText("Email"), "new@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "longenough1");
    await userEvent.type(screen.getByLabelText("Confirm password"), "different123");
    await userEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByText(/do not match/i)).toBeInTheDocument();
  });

  it("shows an inline email error on 409 duplicate", async () => {
    mockFetch({ "POST /auth/register": httpError(409, "Email already registered") });
    renderApp("/signup", { token: null });
    await userEvent.type(await screen.findByLabelText("Email"), "dup@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "longenough1");
    await userEvent.type(screen.getByLabelText("Confirm password"), "longenough1");
    await userEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByText(/account with this email already exists/i)).toBeInTheDocument();
    expect(tokenStore.get()).toBeNull();
  });

  it("registers and lands on the onboarding profile when the profile is default", async () => {
    mockFetch({
      ...authedRoutes,
      "GET /profile": { skills: [], hours_per_week: 10, weeks_available: 8, team_size: 1, compute: "laptop", goal: "portfolio", interests: [], profile_version: 1 },
      "POST /auth/register": { user_id: "u2", access_token: "jwt-2" },
    });
    renderApp("/signup", { token: null });
    await userEvent.type(await screen.findByLabelText("Email"), "new@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "longenough1");
    await userEvent.type(screen.getByLabelText("Confirm password"), "longenough1");
    await userEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByRole("heading", { name: /your profile/i })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/set up your profile first/i)).toBeInTheDocument());
  });

  it("rates password strength", () => {
    expect(passwordStrength("abc").label).toBe("Too short");
    expect(passwordStrength("abcdefgh").score).toBe(1);
    expect(passwordStrength("Abcdefgh12!x").score).toBe(3);
  });
});
