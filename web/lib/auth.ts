/**
 * Shared-secret checks.
 *
 * The machine routes (worker, sync) skip the browser password in middleware.ts
 * and check a bearer token instead. Comparing against a template string such as
 * `Bearer ${process.env.WORKER_TOKEN}` accepts the literal "Bearer undefined"
 * whenever the token is unset, so every check goes through here and fails
 * closed: no configured token means no request is accepted.
 */

/** True when `header` is exactly "Bearer <token>" and the token is configured. */
export function hasBearerToken(header: string | null, token: string | undefined): boolean {
  if (!token || !header?.startsWith("Bearer ")) return false;
  return timingSafeEqual(header.slice("Bearer ".length), token);
}

/** Constant-time compare, so response latency can't be used to guess a secret. */
export function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}
