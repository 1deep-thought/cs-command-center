import type { Hat, SessionStatus } from "@/types/discovery";

export const STATUS_LABEL: Record<SessionStatus, string> = { planned: "Planned", running: "Running", done: "Done" };

/** The dot that stands for a hat. Colour is never the only cue: the step's name says the hat too. */
export const HAT_DOT: Record<Hat, string> = {
  none: "bg-zinc-300 dark:bg-zinc-600",
  blue: "bg-blue-500",
  white: "border border-zinc-400 bg-white",
  green: "bg-emerald-500",
  red: "bg-rose-500",
  yellow: "bg-amber-400",
  black: "bg-zinc-900 dark:border dark:border-zinc-500",
};

/** The banner that says which hat everyone is wearing. */
export const HAT_BANNER: Record<Hat, string> = {
  none: "border-zinc-300 bg-zinc-50 dark:border-zinc-600 dark:bg-zinc-900",
  blue: "border-blue-500 bg-blue-50 dark:bg-blue-950/40",
  white: "border-zinc-400 bg-white dark:bg-zinc-900",
  green: "border-emerald-500 bg-emerald-50 dark:bg-emerald-950/40",
  red: "border-rose-500 bg-rose-50 dark:bg-rose-950/40",
  yellow: "border-amber-400 bg-amber-50 dark:bg-amber-950/30",
  black: "border-zinc-900 bg-zinc-100 dark:border-zinc-400 dark:bg-zinc-800",
};

/** The coloured edge of a point, by the hat it was written under. */
export const HAT_EDGE: Record<Hat, string> = {
  none: "border-l-zinc-300 dark:border-l-zinc-600",
  blue: "border-l-blue-500",
  white: "border-l-zinc-400",
  green: "border-l-emerald-500",
  red: "border-l-rose-500",
  yellow: "border-l-amber-400",
  black: "border-l-zinc-900 dark:border-l-zinc-300",
};
