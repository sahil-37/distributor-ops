import { neon } from "@neondatabase/serverless";
import { drizzle } from "drizzle-orm/neon-http";
import { drizzle as drizzleNode } from "drizzle-orm/node-postgres";
import { Pool } from "pg";

import * as schema from "./schema";

type Db = ReturnType<typeof drizzle<typeof schema>>;

let instance: Db | null = null;

/** True when a database is configured. Only the Product Images screens need
 * one; the overview and Excise Returns work without it. */
export function hasDatabase(): boolean {
  return Boolean(process.env.DATABASE_URL);
}

function isLocal(url: string): boolean {
  try {
    return ["localhost", "127.0.0.1", "::1"].includes(new URL(url).hostname);
  } catch {
    return false;
  }
}

function connect(): Db {
  if (instance) return instance;
  const url = process.env.DATABASE_URL;
  if (!url) {
    throw new Error(
      "DATABASE_URL is not set. Add the Neon connection string to web/.env.local (local) " +
        "or the Vercel project's environment variables (deployed).",
    );
  }
  // A database on this machine (the demo data, or local development) is
  // reached over a normal connection; Neon over its HTTP driver.
  instance = isLocal(url)
    ? (drizzleNode(new Pool({ connectionString: url }), { schema }) as unknown as Db)
    : drizzle(neon(url), { schema });
  return instance;
}

/** Connected on first use, so importing this module never fails by itself. */
export const db: Db = new Proxy({} as Db, {
  get: (_target, prop) => {
    const target = connect();
    const value = Reflect.get(target, prop);
    return typeof value === "function" ? value.bind(target) : value;
  },
});

export { schema };
