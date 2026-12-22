import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { refusalPlace, refusedKey } from "./refusalPlace.ts";

describe("where a refusal belongs", () => {
  it("reads the list and place from the error body", () => {
    assert.deepEqual(
      refusalPlace({ reason: "x", message: "y", field: "areas", place: 1 }),
      {
        field: "areas",
        place: 1,
      },
    );
  });

  it("reads a refusal about a Kind", () => {
    assert.deepEqual(refusalPlace({ field: "kinds", place: 2 }), {
      field: "kinds",
      place: 2,
    });
  });

  it("has none for a refusal about the whole list or something else", () => {
    assert.equal(refusalPlace(undefined), null);
    assert.equal(refusalPlace({ reason: "x", message: "y" }), null);
    assert.equal(refusalPlace({ field: "name", place: 0 }), null);
    assert.equal(refusalPlace({ field: "tracks", place: -1 }), null);
    assert.equal(refusalPlace({ field: "tracks", place: "2" }), null);
  });

  it("finds the item by the key it had when sent, even after it moved", () => {
    const refusal = { field: "tracks" as const, place: 1 };
    assert.equal(refusedKey(refusal, "tracks", [0, 5, 7], [7, 5, 0]), 5);
  });

  it("finds nothing for another list, or for an item removed since", () => {
    const refusal = { field: "tracks" as const, place: 1 };
    assert.equal(refusedKey(refusal, "areas", [0, 5, 7], [0, 5, 7]), null);
    assert.equal(refusedKey(refusal, "tracks", [0, 5, 7], [0, 7]), null);
    assert.equal(refusedKey(null, "tracks", [0], [0]), null);
  });
});
