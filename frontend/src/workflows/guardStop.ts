/** What the Run page says of a Guard that stopped the Run (ADR-0063): where, why and what was Skipped. */

type StepSource = {
  key: string;
  state: string;
  guard_message?: string | null;
};

export type GuardStop = {
  /** The Step whose Guard stopped the Run. */
  key: string;
  /** The Guard's message, as the Run's Notification said it. */
  message: string;
  /** The Steps the Run never came to, in order. */
  skipped: string[];
};

/** The Guard that stopped the Run, or null where none did. The Steps after it are those Skipped. */
export function guardStop(steps: StepSource[]): GuardStop | null {
  const index = steps.findIndex((step) => step.guard_message != null);
  if (index < 0) return null;
  const stopped = steps[index];
  return {
    key: stopped.key,
    message: stopped.guard_message as string,
    skipped: steps
      .slice(index + 1)
      .filter((step) => step.state === "skipped")
      .map((step) => step.key),
  };
}

/** The words under the Step a Guard stopped the Run at: which Steps were Skipped. */
export const skippedLine = (stop: GuardStop) =>
  stop.skipped.length === 0 ? null : `Skipped: ${stop.skipped.join(", ")}`;
