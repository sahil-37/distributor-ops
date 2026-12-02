import { neon } from "@neondatabase/serverless";
import { drizzle } from "drizzle-orm/neon-http";

import * as schema from "./schema";

type Db = ReturnType<typeof drizzle<typeof schema>>;

let instance: Db | null = null;

/** True when a database is configured. Only the Product Images screens need
 * one; the overview and Excise Returns work without it. */
export function hasDatabase(): boolean {
  return Boolean(process.env.DATABASE_URL);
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
  instance = drizzle(neon(url), { schema });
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
