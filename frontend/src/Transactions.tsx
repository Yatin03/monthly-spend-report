import { Pencil } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api, post, type Txn } from "./api";
import { dayName, format, fromPaise, toPaise } from "./money";
import { AccountName, Amount, useApp } from "./ui";

const KINDS: Record<string, string> = {
  transfer: "Transfer, not counted",
  refund: "Refund",
  income: "Income",
  other_credit: "Money in, not counted as income",
  card_payment_unmatched: "Card payment, other side missing",
  emi_principal: "Converted to EMI, not counted",
  foreign: "Foreign currency, not in totals",
};

export function TransactionList({ rows, onChange }: { rows: Txn[]; onChange: () => void }) {
  const [shown, setShown] = useState(100);
  const [editing, setEditing] = useState<number | null>(null);
  if (rows.length === 0) return <p className="py-8 text-soft">No transactions match.</p>;
  return (
    <>
      <ul className="@container">
        {rows.slice(0, shown).map((t) => (
          <li key={t.id} className="border-t border-line py-2.5">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0 flex-1 @3xl:grid @3xl:grid-cols-[6.5rem_minmax(0,1fr)_minmax(0,16rem)] @3xl:gap-x-4">
                <p className="font-medium break-words @3xl:col-start-2 @3xl:row-start-1">
                  {t.description}
                </p>
                <p className="mt-0.5 text-sm text-soft @3xl:col-start-1 @3xl:row-start-1">
                  {dayName(t.date)}
                </p>
                <p className="mt-0.5 flex @3xl:col-start-3 @3xl:row-start-1 flex-wrap items-center gap-x-1.5 text-sm">
                  {t.amount.startsWith("-") && t.kind !== "transfer" && "Paid with "}
                  <AccountName name={t.account} />
                </p>
                <p className="mt-0.5 text-sm text-soft @3xl:col-start-2">
                  {t.splits.length > 0
                    ? `Split: ${t.splits.map((s) => s.category).join(", ")}`
                    : t.category}
                  {KINDS[t.kind] && ` (${KINDS[t.kind]})`}
                </p>
                {t.note && <p className="mt-1 text-sm break-words @3xl:col-start-2">Note: {t.note}</p>}
              </div>
              <div className="flex shrink-0 items-center justify-end gap-2 @3xl:min-w-40">
                <Amount value={t.amount} currency={t.currency} />
                <button
                  type="button"
                  className="btn px-2.5"
                  aria-expanded={editing === t.id}
                  aria-label={`Edit ${t.description}, ${dayName(t.date)}`}
                  onClick={() => setEditing(editing === t.id ? null : t.id)}
                >
                  <Pencil size={16} aria-hidden="true" />
                </button>
              </div>
            </div>
            {editing === t.id && (
              <Editor
                txn={t}
                onDone={() => {
                  setEditing(null);
                  onChange();
                }}
              />
            )}
          </li>
        ))}
      </ul>
      {rows.length > shown && (
        <button type="button" className="btn mt-3" onClick={() => setShown(shown + 200)}>
          Show more ({rows.length - shown} left)
        </button>
      )}
    </>
  );
}

function Editor({ txn, onDone }: { txn: Txn; onDone: () => void }) {
  const { meta, refresh, hidden } = useApp();
  const [category, setCategory] = useState(txn.category);
  const [note, setNote] = useState(txn.note);
  const [parts, setParts] = useState(txn.splits);
  const [similar, setSimilar] = useState<number | null>(null);
  const [error, setError] = useState("");
  const base = `transactions/${txn.id}`;
  const total = toPaise(txn.amount) < 0n ? -toPaise(txn.amount) : toPaise(txn.amount);
  const splitting = parts.length > 0;
  const filled = parts.every((p) => p.category.trim() && p.amount.trim());
  let left: bigint | null = null;
  try {
    left = total - parts.reduce((sum, p) => sum + toPaise(p.amount || "0"), 0n);
  } catch {
    left = null; // an amount is half-typed
  }

  function finish() {
    refresh();
    onDone();
  }

  async function apply(all: boolean) {
    await post(`${base}/category`, { category: category.trim(), similar: all });
    finish();
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      if (note !== txn.note) await post(`${base}/note`, { note });
      if (splitting || txn.splits.length > 0) await post(`${base}/split`, { parts });
      const changed = category.trim() !== txn.category;
      if (splitting || !changed) return finish();
      const query = new URLSearchParams({ category: category.trim() });
      const { count } = await api<{ count: number }>(`${base}/similar?${query}`);
      if (count > 0) setSimilar(count);
      else await apply(false);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (similar !== null)
    return (
      <div className="mt-3 rounded-lg bg-sunk p-4" role="group" aria-label="Apply to similar">
        <p className="text-sm">
          {similar} other {similar === 1 ? "transaction" : "transactions"} from {txn.merchant} could
          also be {category}. Changing them also sets the category for future imports.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" autoFocus className="btn btn-main" onClick={() => apply(true)}>
            Change all {similar + 1}
          </button>
          <button type="button" className="btn" onClick={() => apply(false)}>
            Only this one
          </button>
        </div>
      </div>
    );

  return (
    <form onSubmit={save} className="mt-3 space-y-4 rounded-lg bg-sunk p-4">
      <datalist id="categories">
        {meta.categories.map((c) => (
          <option key={c} value={c} />
        ))}
      </datalist>
      {!splitting && (
        <label className="block">
          <span className="label">Category</span>
          <input
            className="field"
            list="categories"
            required
            maxLength={60}
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          />
        </label>
      )}
      {splitting && (
        <fieldset className="space-y-2">
          <legend className="label">Split between categories</legend>
          {parts.map((p, i) => (
            <div key={i} className="grid grid-cols-[1fr_8rem] gap-2">
              <input
                className="field"
                list="categories"
                required
                maxLength={60}
                aria-label={`Category ${i + 1}`}
                value={p.category}
                onChange={(e) => setParts(edit(parts, i, { category: e.target.value }))}
              />
              <input
                className="field num text-right"
                type={hidden ? "password" : "text"}
                inputMode="decimal"
                required
                aria-label={`Amount ${i + 1}`}
                value={p.amount}
                onChange={(e) => setParts(edit(parts, i, { amount: e.target.value }))}
              />
            </div>
          ))}
          <p className="text-sm" role="status">
            {left === 0n
              ? filled
                ? "The parts add up."
                : "Now move some of the amount to the empty part."
              : left === null
                ? "Enter amounts like 120.50."
                : hidden
                  ? "The parts do not add up yet."
                  : `${format(fromPaise(left))} left to assign.`}
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="btn"
              onClick={() => setParts([...parts, { category: "", amount: "" }])}
            >
              Add a part
            </button>
            <button type="button" className="btn" onClick={() => setParts([])}>
              Remove split
            </button>
          </div>
        </fieldset>
      )}
      <label className="block">
        <span className="label">Note</span>
        <input
          className="field"
          maxLength={500}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className="text-sm font-medium text-warn">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="btn btn-main" disabled={splitting && (left !== 0n || !filled)}>
          Save changes
        </button>
        {!splitting && (
          <button
            type="button"
            className="btn"
            onClick={() =>
              setParts([
                { category: txn.category, amount: fromPaise(total) },
                { category: "", amount: "" },
              ])
            }
          >
            Split it
          </button>
        )}
        <button type="button" className="btn" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function edit<T>(list: T[], index: number, change: Partial<T>): T[] {
  return list.map((item, i) => (i === index ? { ...item, ...change } : item));
}
