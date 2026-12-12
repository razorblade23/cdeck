import type { Panes } from "../panes.ts";

/** What a key press is, as far as the shortcuts care. */
export type KeyPress = {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  /** Where it landed: a text field, a button or link, or anywhere else. */
  target: "text" | "control" | "other";
};

export type DeskKeyAction =
  | { type: "move"; delta: 1 | -1 }
  | { type: "open" }
  | { type: "pick"; index: number }
  | { type: "send" }
  | { type: "close" };

/**
 * What a key press does on the Desk, or null for nothing. Only on desktop (two or more panes).
 * Only Ctrl or Cmd with Enter sends, and it works in a text field, as the note and the Asking
 * reply are typed in one; every single key is silent while typing. Enter leaves a focused button
 * or link to it.
 */
export function deskKeyAction(
  press: KeyPress,
  panes: Panes,
): DeskKeyAction | null {
  if (panes === 1) return null;
  if (
    press.key === "Enter" &&
    (press.ctrlKey || press.metaKey) &&
    !press.altKey
  ) {
    return { type: "send" };
  }
  if (press.ctrlKey || press.metaKey || press.altKey || press.target === "text")
    return null;
  if (press.key === "j") return { type: "move", delta: 1 };
  if (press.key === "k") return { type: "move", delta: -1 };
  if (press.key === "Enter")
    return press.target === "control" ? null : { type: "open" };
  if (press.key === "Escape") return { type: "close" };
  if (/^[1-9]$/.test(press.key))
    return { type: "pick", index: Number(press.key) - 1 };
  return null;
}

/** The key of the row the selection moves to: one step, stopping at the ends. */
export function moveSelection(
  keys: string[],
  selected: string | null,
  delta: 1 | -1,
): string | null {
  if (keys.length === 0) return null;
  const at = selected === null ? -1 : keys.indexOf(selected);
  if (at === -1) return delta === 1 ? keys[0] : keys[keys.length - 1];
  return keys[Math.min(keys.length - 1, Math.max(0, at + delta))];
}

/** The Answer in this place of those the Gate offers, or null if there is none. */
export function answerAt(answers: string[], index: number): string | null {
  return answers[index] ?? null;
}
