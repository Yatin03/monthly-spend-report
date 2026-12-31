import { expect, test } from "vitest";
import type { Flow } from "./api";
import { fold, place } from "./flow";
import { fromPaise, toPaise } from "./money";

const flow = (source: string, target: string, amount: string): Flow => ({
  source,
  target,
  amount,
  query: { category: target },
});
const total = (flows: Flow[]) => fromPaise(flows.reduce((all, f) => all + toPaise(f.amount), 0n));

test("joining small names keeps the total and never points at the wrong transactions", () => {
  const flows = [
    flow("Bank", "Rent", "900.10"),
    flow("Bank", "Food", "50.20"),
    flow("Card", "Food", "60.00"),
    flow("Card", "Fuel", "5.05"),
    flow("Card", "Cash", "4.05"),
  ];
  const folded = fold(flows, "target", 3);
  expect(folded.map((f) => f.target)).toEqual(["Rent", "Food", "Food", "2 others"]);
  expect(total(folded)).toBe(total(flows));
  expect(folded.at(-1)).toMatchObject({ amount: "9.10", query: null });
  expect(fold(flows, "target", 4)).toBe(flows);
  expect(fold(flows, "target", 3, ["Cash"]).map((f) => f.target)).toContain("Cash");
});

test("bars and labels never overlap, and bands fill the bars they join", () => {
  const { nodes, bands, height } = place([
    [flow("Salary", "Dec", "100.00")],
    [flow("Dec", "Rent", "99.00"), flow("Dec", "Tea", "0.50"), flow("Dec", "Tax", "0.50")],
  ]);
  for (const column of [0, 1, 2]) {
    const own = nodes.filter((n) => n.column === column).sort((a, b) => a.slot - b.slot);
    own.slice(1).forEach((n, i) =>
      expect(n.slot).toBeGreaterThanOrEqual(own[i]!.slot + own[i]!.slotHeight),
    );
    expect(own.at(-1)!.slot + own.at(-1)!.slotHeight).toBeLessThanOrEqual(height + 0.01);
  }
  const month = nodes.find((n) => n.name === "Dec")!;
  const leaving = bands.filter((b) => b.source === month).reduce((all, b) => all + b.thick, 0);
  expect(leaving).toBeCloseTo(month.height);
});
