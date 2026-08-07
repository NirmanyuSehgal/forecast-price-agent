import { describe, expect, it } from "vitest";

import {
  SESSION_COOKIE,
  clearSessionCookieOptions,
  isLogoutRoute,
  isPublicPath,
  isTokenRoute,
  sessionCookieOptions,
} from "@/lib/auth";

describe("auth helpers", () => {
  it("recognizes token-issuing routes", () => {
    expect(isTokenRoute("auth/login")).toBe(true);
    expect(isTokenRoute("auth/verify")).toBe(true);
    expect(isTokenRoute("auth/google/token")).toBe(true);
    expect(isTokenRoute("auth/me")).toBe(false);
    expect(isTokenRoute("runs")).toBe(false);
  });

  it("recognizes the logout route", () => {
    expect(isLogoutRoute("auth/logout")).toBe(true);
    expect(isLogoutRoute("auth/login")).toBe(false);
  });

  it("treats auth pages as public", () => {
    expect(isPublicPath("/login")).toBe(true);
    expect(isPublicPath("/register")).toBe(true);
    expect(isPublicPath("/verify-email")).toBe(true);
    expect(isPublicPath("/dashboard")).toBe(false);
    expect(isPublicPath("/settings")).toBe(false);
  });

  it("builds httpOnly session cookie options", () => {
    const opts = sessionCookieOptions(false);
    expect(opts.httpOnly).toBe(true);
    expect(opts.path).toBe("/");
    expect(opts.sameSite).toBe("lax");
    expect(opts.secure).toBe(false);
    expect(opts.maxAge).toBe(72 * 60 * 60);
    expect(sessionCookieOptions(true).secure).toBe(true);
  });

  it("clear cookie options expire immediately", () => {
    const opts = clearSessionCookieOptions();
    expect(opts.maxAge).toBe(0);
    expect(opts.httpOnly).toBe(true);
    expect(opts.path).toBe("/");
  });

  it("uses the fpa_session cookie name", () => {
    expect(SESSION_COOKIE).toBe("fpa_session");
  });
});
