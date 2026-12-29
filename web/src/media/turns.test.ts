import { AT_ONCE, takeTurn } from "./turns";

it("loads a few at a time, and a finished, failed or left one lets the next in", () => {
  const started: number[] = [];
  const over = Array.from({ length: AT_ONCE + 3 }, (_, i) => takeTurn(() => started.push(i)));
  expect(started).toEqual([0, 1, 2]);
  over[4](); // left before its turn
  over[0]();
  over[0](); // twice counts once
  expect(started).toEqual([0, 1, 2, 3]);
  over[1]();
  expect(started).toEqual([0, 1, 2, 3, 5]);
  over.forEach((f) => f());
  const later: number[] = [];
  const rest = [0, 1, 2, 3].map((i) => takeTurn(() => later.push(i)));
  expect(later).toEqual([0, 1, 2]);
  rest.forEach((f) => f());
});
