// What the slash menu offers after "/luminary " in pi and omp: each subcommand with a one-line hint.
// A trailing space in `value` is for subcommands that take an argument, so the user can type it at once.
export const LUMINARY_SUBCOMMANDS = [
  { label: "full", value: "full", description: "Open the inspector: all tabs, per-record permissions and actions" },
  { label: "compact", value: "compact", description: "Pin a small activity panel above the prompt" },
  { label: "close", value: "close", description: "Close the inspector or the panel" },
  { label: "recall", value: "recall ", description: "recall <query> · search your memories" },
  { label: "remember", value: "remember ", description: "remember <text> · save a memory" },
  { label: "forget", value: "forget ", description: "forget <id> · retract a memory" },
  { label: "core", value: "core ", description: "core <id> · always load this memory into the prompt" },
  { label: "uncore", value: "uncore ", description: "uncore <id> · stop always loading this memory" },
  { label: "activity", value: "activity", description: "Show recent memory activity" },
];

/** `getArgumentCompletions` for the /luminary command: the matching subcommands, or null once an argument starts. */
export function luminaryCompletions(prefix: string) {
  if (/\S\s/.test(prefix)) return null; // a subcommand is already typed; what follows is its argument
  const typed = prefix.trim().toLowerCase();
  const options = LUMINARY_SUBCOMMANDS.filter(command => command.label.startsWith(typed));
  return options.length ? options : null;
}
