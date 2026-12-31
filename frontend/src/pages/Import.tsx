import { FileText, Upload } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { post } from "../api";
import { dayName } from "../money";
import { Amount, Notice, Status, useApp } from "../ui";

interface Preview {
  date: string;
  description: string;
  amount: string;
  currency: string;
}
type Mapping = Record<string, string>;
type Result =
  | { status: "unsupported"; message: string }
  | { status: "needs_mapping"; message: string; table: string[][] }
  | {
      status: "ready";
      token: string;
      period: { start: string; end: string };
      rows: number;
      new_rows: number;
      duplicate_rows: number;
      already_imported: boolean;
      verified: boolean;
      gap: string | null;
      reason: string;
      transfers: number;
      mapping: Mapping;
      headers: string[];
      warnings: string[];
      preview: Preview[];
      table: string[][];
    };
interface Details {
  account: string; // an existing account's name, or "" for a new one
  label: string;
  kind: "bank" | "card";
  last4: string;
  period_start: string;
  period_end: string;
  previous_due: string;
  total_due: string;
  due_date: string;
}
interface Item {
  id: number;
  file: File;
  details: Details;
  busy: boolean;
  error: string;
  result?: Result;
}

const BLANK: Details = {
  account: "",
  label: "",
  kind: "bank",
  last4: "",
  period_start: "",
  period_end: "",
  previous_due: "",
  total_due: "",
  due_date: "",
};
let nextId = 1;

export function ImportPage() {
  const { meta, refresh } = useApp();
  const [items, setItems] = useState<Item[]>([]);
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const update = (id: number, change: Partial<Item>) =>
    setItems((all) => all.map((i) => (i.id === id ? { ...i, ...change } : i)));

  function add(files: FileList | null) {
    if (!files) return;
    const first = meta.accounts[0];
    const start: Details = first ? { ...BLANK, account: first.name, ...pick(first) } : BLANK;
    const added = [...files].map((file) => ({
      id: nextId++,
      file,
      details: { ...start },
      busy: false,
      error: "",
    }));
    setMessage("");
    setItems((all) => [...all, ...added]);
  }

  async function check(item: Item, mapping?: Mapping, details = item.details) {
    update(item.id, { busy: true, error: "", details });
    if (item.result?.status === "ready")
      await post("import/cancel", { tokens: [item.result.token] }).catch(() => {});
    const body = new FormData();
    body.set("file", item.file);
    const { account: _, ...fields } = details;
    for (const [key, value] of Object.entries(fields))
      body.set(key, key.endsWith("due") ? value.replace(/,/g, "") : value);
    if (mapping) body.set("mapping", JSON.stringify(mapping));
    try {
      update(item.id, { result: await post<Result>("import/review", body), busy: false });
    } catch (e) {
      update(item.id, { error: (e as Error).message, busy: false, result: undefined });
    }
  }

  /** Several months of one account are the usual case, so its details are typed once. */
  function copyAccount({ account, label, kind, last4 }: Details) {
    setItems((all) =>
      all.map((i) =>
        i.result?.status === "ready"
          ? i
          : { ...i, details: { ...i.details, account, label, kind, last4 } },
      ),
    );
  }

  async function checkAll() {
    const incomplete = waiting.filter((i) => !hasAccount(i.details));
    setMessage(
      incomplete.length > 0
        ? `Add the account name and last 4 digits for: ${incomplete.map((i) => i.file.name).join(", ")}.`
        : "",
    );
    for (const item of waiting) if (hasAccount(item.details)) await check(item);
  }

  function remove(item: Item) {
    if (item.result?.status === "ready")
      post("import/cancel", { tokens: [item.result.token] }).catch(() => {});
    setItems((all) => all.filter((i) => i.id !== item.id));
  }

  const waiting = items.filter((i) => !i.result && !i.busy);
  const ready = items.filter((i) => i.result?.status === "ready" && !i.result.already_imported);

  async function save() {
    setSaving(true);
    const tokens = ready.map((i) => (i.result as Extract<Result, { status: "ready" }>).token);
    try {
      const { saved } = await post<{ saved: number }>("import/commit", { tokens });
      setItems((all) => all.filter((i) => !ready.includes(i)));
      setMessage(`Saved ${saved} ${saved === 1 ? "statement" : "statements"}. No file was kept.`);
      refresh();
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-5">
      <section className="panel">
        <p className="text-soft">
          Add as many CSV or Excel statements as you like, from different banks and cards. You
          review each one before anything is saved.
        </p>
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            add(e.dataTransfer.files);
          }}
          className="mt-4 flex flex-col items-center gap-3 rounded-xl border-2 border-dashed border-strong bg-sunk px-4 py-10 text-center"
        >
          <button type="button" className="btn btn-main" onClick={() => input.current?.click()}>
            <Upload size={16} aria-hidden="true" />
            Choose files
          </button>
          <p className="text-sm text-soft">
            Select several at once with ⌘ or Shift, or drop them here together.
          </p>
          <input
            ref={input}
            type="file"
            multiple
            accept=".csv,.txt,.xlsx"
            className="sr-only"
            tabIndex={-1}
            aria-label="Statement files"
            onChange={(e) => {
              add(e.target.files);
              e.target.value = "";
            }}
          />
        </div>
      </section>

      {items.map((item) => (
        <section key={item.id} className="panel" aria-label={item.file.name}>
          <div className="flex items-start justify-between gap-4">
            <h2 className="flex min-w-0 items-center gap-2">
              <FileText size={18} aria-hidden="true" className="shrink-0 text-soft" />
              <span className="min-w-0 break-all">{item.file.name}</span>
            </h2>
            <button type="button" className="btn" onClick={() => remove(item)}>
              Remove
            </button>
          </div>
          <DetailsForm
            item={item}
            onChange={(details) => update(item.id, { details })}
            onCheck={() => check(item)}
            onCopy={items.length > 1 ? () => copyAccount(item.details) : undefined}
          />
          {item.error && (
            <p role="alert" className="mt-4 font-medium text-warn">
              {item.error}
            </p>
          )}
          {item.result && !item.busy && (
            <Outcome
              item={item}
              result={item.result}
              onMap={(mapping) => check(item, mapping)}
              onPeriod={(start, end) =>
                check(
                  item,
                  item.result?.status === "ready" ? item.result.mapping : undefined,
                  { ...item.details, period_start: start, period_end: end },
                )
              }
            />
          )}
        </section>
      ))}

      <p role="status" className="panel text-sm font-medium empty:hidden">
        {message}
      </p>

      {(ready.length > 0 || waiting.length > 1) && (
        <div className="sticky bottom-0 -mx-1 flex flex-wrap items-center justify-between gap-3 rounded-t-xl border border-line bg-card p-4">
          <p className="text-sm">
            {items.length} {items.length === 1 ? "file" : "files"}, {ready.length} ready to save
          </p>
          <div className="flex flex-wrap gap-2">
            {waiting.length > 1 && (
              <button
                type="button"
                className={`btn ${ready.length === 0 ? "btn-main" : ""}`}
                onClick={checkAll}
              >
                Check all {waiting.length} files
              </button>
            )}
            {ready.length > 0 && (
              <button type="button" className="btn btn-main" onClick={save} disabled={saving}>
                {saving
                  ? "Saving…"
                  : `Save ${ready.length === 1 ? "statement" : `all ${ready.length}`}`}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

const hasAccount = (d: Details) => d.label.trim() !== "" && /^[0-9]{4}$/.test(d.last4);

const pick = (a: { label: string; kind: "bank" | "card"; last4: string }) => ({
  label: a.label,
  kind: a.kind,
  last4: a.last4,
});

function DetailsForm({
  item,
  onChange,
  onCheck,
  onCopy,
}: {
  item: Item;
  onChange: (d: Details) => void;
  onCheck: () => void;
  onCopy?: () => void;
}) {
  const { meta } = useApp();
  const d = item.details;
  const set = (key: keyof Details) => (e: { target: { value: string } }) =>
    onChange({ ...d, [key]: e.target.value });
  const text = (key: keyof Details, label: string, more: object = {}) => (
    <label>
      <span className="label">{label}</span>
      <input className="field" value={d[key]} onChange={set(key)} {...more} />
    </label>
  );
  return (
    <form
      className="mt-4"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        onCheck();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {meta.accounts.length > 0 && (
          <label>
            <span className="label">Account</span>
            <select
              className="field"
              value={d.account}
              onChange={(e) => {
                const found = meta.accounts.find((a) => a.name === e.target.value);
                onChange({ ...d, account: e.target.value, ...(found ? pick(found) : BLANK_ACCOUNT) });
              }}
            >
              {meta.accounts.map((a) => (
                <option key={a.name}>{a.name}</option>
              ))}
              <option value="">New account</option>
            </select>
          </label>
        )}
        {d.account === "" && (
          <>
            {text("label", "Account name", { required: true, maxLength: 60 })}
            <label>
              <span className="label">Type</span>
              <select className="field" value={d.kind} onChange={set("kind")}>
                <option value="bank">Bank account</option>
                <option value="card">Credit card</option>
              </select>
            </label>
            {text("last4", "Last 4 digits", {
              required: true,
              pattern: "[0-9]{4}",
              maxLength: 4,
              inputMode: "numeric",
              title: "Exactly four digits",
            })}
          </>
        )}
        {text("period_start", "Statement starts", { type: "date", required: d.period_end !== "" })}
        {text("period_end", "Statement ends", {
          type: "date",
          required: d.period_start !== "",
          min: d.period_start,
        })}
        {d.kind === "card" && (
          <>
            {text("previous_due", "Previous due", { inputMode: "decimal" })}
            {text("total_due", "Total due", { inputMode: "decimal" })}
            {text("due_date", "Due date", { type: "date" })}
          </>
        )}
      </div>
      <p className="mt-2 text-sm text-soft">
        {d.kind === "card"
          ? "Dates and dues are optional. With both dues, BillDiff can check that the statement adds up."
          : "Dates are optional. Leave them empty to use the first and last row."}
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="submit" className="btn" disabled={item.busy}>
          {item.busy ? "Reading file…" : item.result ? "Check again" : "Check file"}
        </button>
        {onCopy && (
          <button type="button" className="btn" onClick={onCopy} disabled={!hasAccount(d)}>
            Use this account for every file
          </button>
        )}
      </div>
    </form>
  );
}
const BLANK_ACCOUNT = { label: "", kind: "bank" as const, last4: "" };

function Outcome({
  item,
  result,
  onMap,
  onPeriod,
}: {
  item: Item;
  result: Result;
  onMap: (m: Mapping) => void;
  onPeriod: (start: string, end: string) => void;
}) {
  if (result.status === "unsupported")
    return (
      <div className="mt-5">
        <Notice title="This file cannot be read">
          {sentence(result.message)} Most banks also offer the statement as CSV or Excel.
        </Notice>
      </div>
    );
  if (result.status === "needs_mapping")
    return (
      <div className="mt-5 space-y-4">
        <Notice title="Tell BillDiff which columns to use">{sentence(result.message)}</Notice>
        {result.table.length > 0 && <Mapper table={result.table} start={{}} onApply={onMap} />}
      </div>
    );
  if (result.already_imported)
    return (
      <div className="mt-5">
        <Notice title="You have already imported this file" />
      </div>
    );
  const { start, end } = result.period;
  const full = wholeMonths(start, end);
  return (
    <div className="mt-5 space-y-4 border-t border-line pt-5">
      <Status ok={result.verified}>
        {result.verified ? (
          "Verified: the statement adds up"
        ) : result.gap ? (
          <>
            Not verified: out by <Amount value={result.gap.replace("-", "")} />
          </>
        ) : (
          `Not verified: ${result.reason}`
        )}
      </Status>
      {result.gap && !result.verified && (
        <p className="text-sm text-soft">
          A row may be missing or misread, or a due amount may be mistyped. You can still save it,
          and it stays marked as not verified.
        </p>
      )}
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-4">
        <Fact name="Period" value={`${dayName(start)} to ${dayName(end)}`} />
        <Fact name="New rows" value={String(result.new_rows)} />
        <Fact name="Already saved" value={String(result.duplicate_rows)} />
        <Fact name="Transfers matched" value={String(result.transfers)} />
      </dl>
      {!item.details.period_start && (full.start !== start || full.end !== end) && (
        <p className="text-sm">
          If this file covers {dayName(full.start)} to {dayName(full.end)},{" "}
          <button
            type="button"
            className="link font-medium"
            onClick={() => onPeriod(full.start, full.end)}
          >
            use the full month
          </button>{" "}
          so it can be compared.
        </p>
      )}
      {result.warnings.length > 0 && (
        <ul className="space-y-1 text-sm text-soft">
          {result.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <PreviewTable rows={result.preview} total={result.rows} />
      <details>
        <summary className="text-sm font-medium">Change how columns are read</summary>
        <div className="mt-3">
          <Mapper
            table={result.table}
            start={result.mapping}
            headers={result.headers}
            onApply={onMap}
          />
        </div>
      </details>
    </div>
  );
}

function Fact({ name, value }: { name: string; value: string }) {
  return (
    <div>
      <dt className="text-soft">{name}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}

function PreviewTable({ rows, total }: { rows: Preview[]; total: number }) {
  return (
    <div
      className="max-h-80 overflow-auto rounded-lg border border-line"
      tabIndex={0}
      role="region"
      aria-label="Rows in this file"
    >
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-sunk text-left">
          <tr>
            <th className="px-3 py-2 font-medium">Date</th>
            <th className="px-3 py-2 font-medium">Description</th>
            <th className="px-3 py-2 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-line">
              <td className="px-3 py-2 whitespace-nowrap">{dayName(r.date)}</td>
              <td className="px-3 py-2 break-words">{r.description}</td>
              <td className="px-3 py-2 text-right">
                <Amount value={r.amount} currency={r.currency} signed />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {total > rows.length && (
        <p className="p-3 text-sm text-soft">
          Showing the first {rows.length} of {total} rows.
        </p>
      )}
    </div>
  );
}

const ROLES: [string, string][] = [
  ["date", "Date"],
  ["description", "Description"],
  ["debit", "Money out"],
  ["credit", "Money in"],
  ["amount", "Amount (one column)"],
  ["drcr", "Dr or Cr"],
  ["balance", "Balance"],
  ["currency", "Currency"],
];

function Mapper({
  table,
  start,
  headers,
  onApply,
}: {
  table: string[][];
  start: Mapping;
  headers?: string[];
  onApply: (m: Mapping) => void;
}) {
  const guess = table.findIndex((row) => row.filter((c) => c.trim()).length >= 3);
  const found = headers ? table.findIndex((row) => headers.every((h) => row.includes(h))) : guess;
  const [row, setRow] = useState(Math.max(0, found));
  const [mapping, setMapping] = useState(start);
  const columns = [...new Set((table[row] ?? []).filter((c) => c.trim()))];
  const usable =
    mapping.date && mapping.description && (mapping.amount || mapping.debit || mapping.credit);
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        onApply(Object.fromEntries(Object.entries(mapping).filter(([, v]) => v)));
      }}
    >
      <label className="block">
        <span className="label">Row with the column names</span>
        <select
          className="field"
          value={row}
          onChange={(e) => {
            setRow(Number(e.target.value));
            setMapping({});
          }}
        >
          {table.map((cells, i) => (
            <option key={i} value={i}>
              {cells.filter((c) => c.trim()).join(" | ").slice(0, 110)}
            </option>
          ))}
        </select>
      </label>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {ROLES.map(([role, name]) => (
          <label key={role}>
            <span className="label">{name}</span>
            <select
              className="field"
              value={mapping[role] ?? ""}
              onChange={(e) => setMapping({ ...mapping, [role]: e.target.value })}
            >
              <option value="">Not used</option>
              {columns.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
        ))}
      </div>
      {mapping.amount && !mapping.drcr && (
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 accent-(--accent)"
            checked={mapping.positive_means === "out"}
            onChange={(e) =>
              setMapping({ ...mapping, positive_means: e.target.checked ? "out" : "in" })
            }
          />
          Plain positive amounts are money out
        </label>
      )}
      <button type="submit" className="btn" disabled={!usable}>
        Use these columns
      </button>
    </form>
  );
}

const sentence = (text: string) => `${text.charAt(0).toUpperCase()}${text.slice(1)}.`;

function wholeMonths(start: string, end: string) {
  const last = new Date(Date.UTC(Number(end.slice(0, 4)), Number(end.slice(5, 7)), 0));
  return { start: `${start.slice(0, 7)}-01`, end: last.toISOString().slice(0, 10) };
}
