import { laterTimes, whenText } from "./times";

const labels = (d: Date) => laterTimes(d).map((w) => `${w.label} ${new Date(w.at * 1000).toString().slice(0, 21)}`);

it("offers times that make sense from now", () => {
  expect(labels(new Date(2026, 11, 30, 10, 30))).toEqual([ // a Wednesday morning
    "In 1 hour Wed Dec 30 2026 11:30", "This evening Wed Dec 30 2026 18:00", "Tomorrow morning Thu Dec 31 2026 09:00", "Next Monday Mon Jan 04 2027 09:00"]);
  expect(labels(new Date(2027, 0, 3, 17, 0)).map((l) => l.slice(0, 16))).toEqual(["In 1 hour Sun Ja", "Tomorrow morning"]); // Sunday: tomorrow is Monday
  expect(labels(new Date(2027, 0, 4, 9, 0)).at(-1)).toBe("Next Monday Mon Jan 11 2027 09:00");
});

it("says the day when it is not today", () => {
  const at = (d: number, h: number) => new Date(2026, 11, d, h).getTime() / 1000;
  expect(whenText(at(30, 18), at(30, 10))).toMatch(/^0?6:00|^18:00/);
  expect(whenText(at(31, 9), at(30, 10))).toMatch(/^Thu /);
});
