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
