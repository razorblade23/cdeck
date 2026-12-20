import assert from "node:assert/strict";
import { test } from "node:test";
import { saveThenDiscard } from "./draftSave.ts";

test("a save that succeeds is followed by discarding the Draft", async () => {
  const calls: string[] = [];
  const outcome = await saveThenDiscard(
    async () => {
      calls.push("save");
      return "written";
    },
    async () => {
      calls.push("discard");
    },
  );
  assert.deepEqual(calls, ["save", "discard"]);
  assert.deepEqual(outcome, { written: "written", discardFailure: null, newerDraft: false });
});

test("a refused save rejects and never discards the Draft", async () => {
  const calls: string[] = [];
  await assert.rejects(
    saveThenDiscard(
      async () => {
        throw new Error("refused");
      },
      async () => {
        calls.push("discard");
      },
    ),
    /refused/,
  );
  assert.deepEqual(calls, []);
});

test("a Draft that could not be discarded leaves the save standing, saying why", async () => {
  const outcome = await saveThenDiscard(
    async () => "written",
    async () => {
      throw new Error("There is no Draft");
    },
  );
  assert.deepEqual(outcome, {
    written: "written",
    discardFailure: "There is no Draft",
    newerDraft: false,
  });
});

test("a newer Draft that arrived meanwhile is kept, and the save stands", async () => {
  const outcome = await saveThenDiscard(
    async () => "written",
    async () => {
      throw Object.assign(new Error("replaced"), { reason: "draft_replaced" });
    },
  );
  assert.deepEqual(outcome, {
    written: "written",
    discardFailure: null,
    newerDraft: true,
  });
});
