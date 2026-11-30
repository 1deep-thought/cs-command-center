import "server-only";
import type { SessionListItem, SessionView } from "@/types/discovery";
import { apiBase } from "./api";
import { AuthRequiredError, NotAuthorizedError, getIdToken } from "./auth";

/** Server-side GET against the Discovery API. Null on 404; auth problems throw. */
async function discoveryGet<T>(path: string): Promise<T | null> {
  const token = await getIdToken();
  const res = await fetch(`${apiBase()}/api/py/discovery${path}`, {
    cache: "no-store",
    headers: { Authorization: `Bearer ${token}` },
  });
  if (res.status === 401) throw new AuthRequiredError(true);
  if (res.status === 403) throw new NotAuthorizedError();
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Discovery API ${res.status}`);
  return res.json() as Promise<T>;
}

export async function getSessions(): Promise<SessionListItem[]> {
  return (await discoveryGet<SessionListItem[]>("")) ?? [];
}

const SESSION_ID = /^[A-Za-z0-9_-]{1,64}$/;

export async function getSession(sessionId: string): Promise<SessionView | null> {
  if (!SESSION_ID.test(sessionId)) return null;
  return discoveryGet<SessionView>(`/${sessionId}`);
}
