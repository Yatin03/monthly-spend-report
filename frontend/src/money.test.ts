import { expect, test } from "vitest";
import { biggestFirst, fileTitle, dayName, format, fromPaise, periodName, share, toPaise } from "./money";
import { foldSmall, layout } from "./steps";

test("Indian grouping matches the Python formatter", () => {
  expect(format("123456.78")).toBe("₹1,23,456.78");
  expect(format("1234567")).toBe("₹12,34,567.00");
  expect(format("999.5")).toBe("₹999.50");
  expect(format("-1000")).toBe("−₹1,000.00");
  expect(format("150", { signed: true })).toBe("+₹150.00");
  expect(format("1234567.5", { currency: "USD" })).toBe("USD 1,234,567.50");
});

test("money survives values a float would round", () => {
  expect(fromPaise(toPaise("90071992547409.93"))).toBe("90071992547409.93");
  expect(toPaise("0.10") + toPaise("0.20")).toBe(toPaise("0.30"));
  expect(() => toPaise("1.234")).toThrow();
});

test("dates read naturally", () => {
  expect(dayName("2026-11-05")).toBe("5 Nov 2026");
  expect(periodName("2026-10-15", "2026-11-14")).toBe("15 Oct to 14 Nov 2026");
  expect(periodName("2026-12-15", "2027-01-14")).toBe("15 Dec 2026 to 14 Jan 2027");
});

test("a share is only shown when it means something", () => {
  expect(share(1n, 3n)).toBe(33);
  expect(share(2n, 3n)).toBe(67);
  expect(share(5n, 5n)).toBe(100);
  for (const [part, total] of [[-5n, 10n], [5n, 0n], [5n, 3n]] as const)
    expect(share(part, total)).toBeNull();
});

test("folding small steps keeps the exact total", () => {
  const steps = Array.from({ length: 30 }, (_, i) => ({
    name: `m${i}`,
    delta: fromPaise(BigInt((i % 2 ? -1 : 1) * (i * 1337 + 1))),
  }));
  const sum = (list: { delta: string }[]) => list.reduce((t, s) => t + toPaise(s.delta), 0n);
  const folded = foldSmall(steps);
  expect(folded).toHaveLength(12);
  expect(sum(folded)).toBe(sum(steps));
});

test("the largest amount comes first, in or out", () => {
  const order = (list: string[]) => biggestFirst(list, (x) => x);
  expect(order(["-5.00", "100.00", "-2000.50", "5.00"])).toEqual(["-2000.50", "100.00", "-5.00", "5.00"]);
  const few = ["-1", "3", "-2"].map((delta) => ({ name: delta, delta }));
  expect(foldSmall(few).map((s) => s.delta)).toEqual(["3", "-2", "-1"]);
});

test("each bar starts where the last one ended", () => {
  const { bars, start, end } = layout("100", [
    { name: "a", delta: "50" },
    { name: "b", delta: "-80" },
    { name: "c", delta: "10" },
  ]);
  expect(bars[0]!.left).toBeCloseTo(start);
  expect(bars[1]!.left + bars[1]!.width).toBeCloseTo(bars[0]!.left + bars[0]!.width);
  expect(bars[2]!.left).toBeCloseTo(bars[1]!.left);
  expect(bars[2]!.left + bars[2]!.width).toBeCloseTo(end);
  expect(bars.map((b) => b.up)).toEqual([true, false, true]);
});

test("file names are shown without account or card numbers", () => {
  expect(fileTitle("HDFCBank_50100123456789_nov.xlsx")).toBe("HDFCBank_…_nov.xlsx");
  expect(fileTitle("card XX1234 2026-11.pdf")).toBe("card … 2026-11.pdf");
  expect(fileTitle("4321 5678 9012 3456.pdf")).toBe("….pdf");
  expect(fileTitle("card-9876.csv")).toBe("card-….csv");
});
