import assert from "node:assert/strict";
import { test } from "node:test";
import { guardStop, skippedLine } from "./guardStop.ts";

const step = (
  key: string,
  state: string,
  guard_message: string | null = null,
) => ({
  key,
  state,
  guard_message,
});

test("a Run no Guard stopped has no stop", () => {
  assert.equal(
    guardStop([step("a", "succeeded"), step("b", "succeeded")]),
    null,
  );
});

test("the stop names the Step, its message and the Steps Skipped after it", () => {
  const stop = guardStop([
    step("implement", "succeeded", "Stopped: blocked"),
    step("inside", "skipped"),
    step("last", "skipped"),
  ]);

  assert.deepEqual(stop, {
    key: "implement",
    message: "Stopped: blocked",
    skipped: ["inside", "last"],
  });
  assert.equal(skippedLine(stop!), "Skipped: inside, last");
});

test("a Guard on the last Step skipped nothing and says no Skipped line", () => {
  const stop = guardStop([step("implement", "succeeded", "Stop")]);

  assert.deepEqual(stop?.skipped, []);
  assert.equal(skippedLine(stop!), null);
});
