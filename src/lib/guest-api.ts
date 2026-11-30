import "server-only";
import type { GuestPlan, GuestPovListItem, Me } from "@/types/guest";
import { apiBase } from "./api";
import { AuthRequiredError, NotAuthorizedError, getIdToken } from "./auth";

/** Server-side GET against the guest API (the routes a prospect can use). Null on 404. */
async function guestGet<T>(path: string): Promise<T | null> {
  const token = await getIdToken();
  const res = await fetch(`${apiBase()}/api/py/guest${path}`, {
    cache: "no-store",
    headers: { Authorization: `Bearer ${token}` },
  });
  if (res.status === 401) throw new AuthRequiredError(true);
  if (res.status === 403) throw new NotAuthorizedError(); // neither staff nor invited to a PoV
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Guest API ${res.status}`);
  return res.json() as Promise<T>;
}

/** Who is signed in: Delphina staff or a prospect. Throws NotAuthorizedError for anyone else. */
export async function getMe(): Promise<Me> {
  const me = await guestGet<Me>("/me");
  if (me === null) throw new Error("Guest API: /me not found");
  return me;
}

export async function getGuestPovs(): Promise<GuestPovListItem[]> {
  return (await guestGet<GuestPovListItem[]>("/povs")) ?? [];
}

const POV_ID = /^[A-Za-z0-9_-]{1,64}$/;

export async function getGuestPlan(povId: string): Promise<GuestPlan | null> {
  if (!POV_ID.test(povId)) return null;
  return guestGet<GuestPlan>(`/povs/${povId}/plan`);
}
