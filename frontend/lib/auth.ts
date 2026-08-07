export const SESSION_COOKIE = "fpa_session";

export const SESSION_TTL_HOURS = 72;

export function sessionMaxAgeSeconds(): number {
  return SESSION_TTL_HOURS * 60 * 60;
}

export interface CookieOptions {
  httpOnly: boolean;
  path: string;
  maxAge: number;
  sameSite: "lax";
  secure: boolean;
}

export function sessionCookieOptions(secure: boolean): CookieOptions {
  return {
    httpOnly: true,
    path: "/",
    maxAge: sessionMaxAgeSeconds(),
    sameSite: "lax",
    secure,
  };
}

export function clearSessionCookieOptions(): CookieOptions {
  return { ...sessionCookieOptions(false), maxAge: 0 };
}

export const TOKEN_ROUTES = new Set(["auth/login", "auth/verify", "auth/google/token"]);

export function isTokenRoute(path: string): boolean {
  return TOKEN_ROUTES.has(path);
}

export function isLogoutRoute(path: string): boolean {
  return path === "auth/logout";
}

const PUBLIC_PATHS = ["/login", "/register", "/verify-email"];

export function isPublicPath(pathname: string): boolean {
  return PUBLIC_PATHS.some(
    (p) => pathname === p || pathname.startsWith(`${p}/`),
  );
}
