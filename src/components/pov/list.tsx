import { NoAccessCard, SignInCard, SignOutButton } from "@/components/auth/sign-in";
import { HEADER_ROW } from "@/components/renewals/layout";
import { AuthRequiredError, NotAuthorizedError } from "@/lib/auth";
import { getGuestPovs } from "@/lib/guest-api";
import { getPovList, getViewerEmail } from "@/lib/pov-api";
import type { GuestPovListItem } from "@/types/guest";
import type { PovListItem } from "@/types/pov";
import { GuestList } from "./guest-views";
import { PovListView } from "./list-view";
import { NewPovForm } from "./new-pov-form";

export const LIST_TITLE = "Proof of Value";

export function ListTitle() {
  return (
    <h1 className="text-[15px] leading-7 font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">{LIST_TITLE}</h1>
  );
}

// Async server component: uncached API fetch, so it must render inside <Suspense>.
export async function PovList() {
  let povs: PovListItem[];
  let viewer: string | null;
  try {
    [povs, viewer] = await Promise.all([getPovList(), getViewerEmail()]);
  } catch (error) {
    if (error instanceof AuthRequiredError) return <SignInCard expired={error.expired} />;
    if (!(error instanceof NotAuthorizedError)) throw error;
    // Not Delphina staff: a prospect sees the plans they are invited to; anyone else, no access.
    let mine: GuestPovListItem[];
    try {
      mine = await getGuestPovs();
    } catch (again) {
      if (again instanceof AuthRequiredError) return <SignInCard expired={again.expired} />;
      if (again instanceof NotAuthorizedError) return <NoAccessCard />;
      throw again;
    }
    return <GuestList povs={mine} />;
  }
  return (
    <>
      <header className={HEADER_ROW}>
        <ListTitle />
        <NewPovForm />
      </header>
      <PovListView povs={povs} viewer={viewer} />
      <div className="flex h-4 items-center justify-end">
        <SignOutButton variant="link" />
      </div>
    </>
  );
}
