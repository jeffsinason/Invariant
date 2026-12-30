import { expect, it } from "vitest";

it("deliberately fails to prove a failing test turns the run red", () => {
  expect(true).toBe(false);
});
