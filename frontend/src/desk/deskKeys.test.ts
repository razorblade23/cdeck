import assert from "node:assert/strict";
import { test } from "node:test";
import {
  answerAt,
  deskKeyAction,
  moveSelection,
  type KeyPress,
} from "./deskKeys.ts";

const press = (key: string, extra: Partial<KeyPress> = {}): KeyPress => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: false,
  target: "other",
  ...extra,
});

test("j and k move the selection, Enter opens it, Esc closes the sheet", () => {
  assert.deepEqual(deskKeyAction(press("j"), 2), { type: "move", delta: 1 });
  assert.deepEqual(deskKeyAction(press("k"), 3), { type: "move", delta: -1 });
  assert.deepEqual(deskKeyAction(press("Enter"), 2), { type: "open" });
  assert.deepEqual(deskKeyAction(press("Escape"), 3), { type: "close" });
});

test("1 to 9 select an Answer and 0 does nothing", () => {
  assert.deepEqual(deskKeyAction(press("1"), 2), { type: "pick", index: 0 });
  assert.deepEqual(deskKeyAction(press("9"), 2), { type: "pick", index: 8 });
  assert.equal(deskKeyAction(press("0"), 2), null);
});

test("only Ctrl or Cmd with Enter sends; no single key does", () => {
  assert.deepEqual(deskKeyAction(press("Enter", { ctrlKey: true }), 2), {
    type: "send",
  });
  assert.deepEqual(deskKeyAction(press("Enter", { metaKey: true }), 2), {
    type: "send",
  });
  for (const key of ["Enter", "1", "j", " ", "y"]) {
    assert.notEqual(deskKeyAction(press(key), 2)?.type, "send");
  }
  assert.equal(deskKeyAction(press("Enter", { altKey: true }), 2), null);
});

test("nothing but Ctrl or Cmd with Enter acts while typing in a text field", () => {
  for (const key of ["j", "k", "Enter", "Escape", "1"]) {
    assert.equal(deskKeyAction(press(key, { target: "text" }), 2), null);
  }
  assert.deepEqual(
    deskKeyAction(press("Enter", { ctrlKey: true, target: "text" }), 2),
    {
      type: "send",
    },
  );
});

test("Enter on a focused button or link is left to it, so it does not also open the selection", () => {
  assert.equal(deskKeyAction(press("Enter", { target: "control" }), 2), null);
  assert.deepEqual(deskKeyAction(press("j", { target: "control" }), 2), {
    type: "move",
    delta: 1,
  });
});

test("modified keys are not shortcuts", () => {
  assert.equal(deskKeyAction(press("j", { ctrlKey: true }), 2), null);
  assert.equal(deskKeyAction(press("1", { metaKey: true }), 2), null);
  assert.equal(deskKeyAction(press("j", { altKey: true }), 2), null);
});

test("the shortcuts are inactive on phone widths", () => {
  for (const key of ["j", "k", "Enter", "Escape", "1"]) {
    assert.equal(deskKeyAction(press(key), 1), null);
  }
  assert.equal(deskKeyAction(press("Enter", { ctrlKey: true }), 1), null);
});

test("the selection moves one row, stops at the ends and starts at the first", () => {
  const keys = ["a", "b", "c"];
  assert.equal(moveSelection(keys, null, 1), "a");
  assert.equal(moveSelection(keys, null, -1), "c");
  assert.equal(moveSelection(keys, "a", 1), "b");
  assert.equal(moveSelection(keys, "c", 1), "c");
  assert.equal(moveSelection(keys, "a", -1), "a");
  assert.equal(moveSelection(keys, "gone", 1), "a");
  assert.equal(moveSelection([], "a", 1), null);
});

test("an Answer is picked by its place, or not at all past the last", () => {
  assert.equal(answerAt(["go", "no"], 1), "no");
  assert.equal(answerAt(["go", "no"], 2), null);
});
