import { CreditCard, FileText, Landmark, Upload } from "lucide-react";
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { post } from "../api";
import { dayName, fileTitle } from "../money";
import { Amount, Notice, Status, useApp } from "../ui";

interface Preview {
  date: string;
  description: string;
  amount: string;
  currency: string;
}
type Mapping = Record<string, string>;
type Kind = "bank" | "card";
interface Ready {
  status: "ready";
  token: string;
  account: string;
  kind: Kind;
  new_account: boolean;
  previous_due: string;
  total_due: string;
  due_date: string;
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
}
type Result =
  | { status: "unsupported"; message: string }
  | { status: "needs_password"; wrong: boolean }
  | { status: "needs_kind"; message: string }
  | { status: "needs_mapping"; message: string; table: string[][] }
  | Ready;
/** What the user corrected. Until then everything is read from the file. */
interface Details {
  label: string;
  kind: Kind;
  period_start: string;
  period_end: string;
  previous_due: string;
  total_due: string;
  due_date: string;
}
interface Choices {
  kind?: Kind;
  password?: string; // kept on this page only, and gone once the file is saved or removed
  mapping?: Mapping;
  details?: Details;
}
interface Item extends Choices {
  id: number;
  file: File;
  busy: boolean;
  error: string;
  result?: Result;
}

const KINDS = { bank: "Bank account", card: "Credit card" };
const detailsOf = (r: Ready): Details => ({
  label: r.account,
  kind: r.kind,
  period_start: r.period.start,
  period_end: r.period.end,
  previous_due: r.previous_due,
  total_due: r.total_due,
  due_date: r.due_date,
});
const isReady = (i: Item): i is Item & { result: Ready } =>
  i.result?.status === "ready" && !i.busy && !i.result.already_imported;
let nextId = 1;

export function ImportPage() {
  const { refresh } = useApp();
  const [items, setItems] = useState<Item[]>([]);
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const update = (id: number, change: Partial<Item>) =>
    setItems((all) => all.map((i) => (i.id === id ? { ...i, ...change } : i)));

  async function add(files: FileList | null) {
    if (!files) return;
    const added: Item[] = [...files].map((file) => ({ id: nextId++, file, busy: true, error: "" }));
    setMessage("");
    setItems((all) => [...all, ...added]);
    for (const item of added) await check(item);
  }

  async function check(item: Item, choices: Choices = {}) {
    const { kind, password, mapping, details } = { ...item, ...choices };
    update(item.id, { ...choices, busy: true, error: "" });
    if (item.result?.status === "ready")
      await post("import/cancel", { tokens: [item.result.token] }).catch(() => {});
    const body = new FormData();
    body.set("file", item.file);
    if (kind) body.set("kind", kind);
    if (password) body.set("password", password);
    if (mapping) body.set("mapping", JSON.stringify(mapping));
    if (details) {
      body.set("corrected", "true");
      for (const [key, value] of Object.entries(details))
        body.set(key, key.endsWith("due") ? value.replace(/,/g, "") : value);
    }
    try {
      update(item.id, { result: await post<Result>("import/review", body), busy: false });
    } catch (e) {
      update(item.id, { error: (e as Error).message, busy: false, result: undefined });
    }
  }

  /** Answers one file's question, and the same question on the other files when asked to. */
  async function answer(item: Item, choices: Choices, others: Item[]) {
    for (const i of [item, ...others]) await check(i, choices);
  }

  function remove(item: Item) {
    if (item.result?.status === "ready")
      post("import/cancel", { tokens: [item.result.token] }).catch(() => {});
    setItems((all) => all.filter((i) => i.id !== item.id));
  }

  const ready = items.filter(isReady);
  const reading = items.filter((i) => i.busy).length;

  async function save() {
    setSaving(true);
    try {
      const tokens = ready.map((i) => i.result.token);
      const { saved } = await post<{ saved: number }>("import/commit", { tokens });
      const done = new Set(ready.map((i) => i.id));
      setItems((all) => all.filter((i) => !done.has(i.id)));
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
          Add as many PDF, Excel or CSV statements as you like. Monthly Spend Report finds the bank, the dates
          and the transactions, and shows you each one before anything is saved.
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
            accept=".pdf,.xlsx,.csv,.txt"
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

      {items.map((item) => {
        const { result } = item;
        const same = items.filter(
          (i) => i.id !== item.id && !i.busy && i.result?.status === result?.status,
        );
        const known = result?.status === "ready" ? result : undefined;
        const Icon = !known ? FileText : known.kind === "card" ? CreditCard : Landmark;
        return (
          <section key={item.id} className="panel" aria-label={fileTitle(item.file.name)}>
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <h2 className="flex items-center gap-2">
                  <Icon size={18} aria-hidden="true" className="shrink-0 text-soft" />
                  <span className="min-w-0 break-words">
                    {known ? known.account : fileTitle(item.file.name)}
                  </span>
                </h2>
                {known && (
                  <p className="mt-1 text-sm wrap-anywhere text-soft">
                    {KINDS[known.kind]}
                    {known.new_account && ", new"} · {fileTitle(item.file.name)}
                  </p>
                )}
              </div>
              <button type="button" className="btn" onClick={() => remove(item)}>
                Remove
              </button>
            </div>
            {item.busy && (
              <p role="status" className="mt-4 text-sm text-soft">
                Reading file…
              </p>
            )}
            {item.error && (
              <p role="alert" className="mt-4 font-medium text-warn">
                {item.error}
              </p>
            )}
            {result && !item.busy && (
              <div className="mt-5">
                {result.status === "needs_password" ? (
                  <Password
                    wrong={result.wrong}
                    others={same.length}
                    onOpen={(password, all) => answer(item, { password }, all ? same : [])}
                  />
                ) : result.status === "needs_kind" ? (
                  <WhichKind
                    others={same.length}
                    onPick={(kind, all) => answer(item, { kind }, all ? same : [])}
                  />
                ) : (
                  <Outcome
                    result={result}
                    onMap={(mapping) => check(item, { mapping })}
                    onDetails={(details) => check(item, { details, kind: details.kind })}
                  />
                )}
              </div>
            )}
          </section>
        );
      })}

      <p role="status" className="panel text-sm font-medium empty:hidden">
        {message}
      </p>

      {ready.length > 0 && (
        <div className="sticky bottom-0 -mx-1 flex flex-wrap items-center justify-between gap-3 rounded-t-xl border border-line bg-card p-4">
          <p className="text-sm">
            {items.length} {items.length === 1 ? "file" : "files"}, {ready.length} ready to save
          </p>
          <button
            type="button"
            className="btn btn-main"
            onClick={save}
            disabled={saving || reading > 0}
          >
            {saving ? "Saving…" : `Save ${ready.length === 1 ? "statement" : `all ${ready.length}`}`}
          </button>
        </div>
      )}
    </div>
  );
}

function Others({ count, children }: { count: number; children: ReactNode }) {
  if (count === 0) return null;
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" name="all" className="size-4 accent-(--accent)" />
      {children} {count} other {count === 1 ? "file" : "files"}
    </label>
  );
}

function Password({
  wrong,
  others,
  onOpen,
}: {
  wrong: boolean;
  others: number;
  onOpen: (password: string, all: boolean) => void;
}) {
  return (
    <form
      className="space-y-3"
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        onOpen(String(form.get("password")), form.has("all"));
      }}
    >
      <Notice title={wrong ? "That password did not open this file" : "This file is locked"}>
        Banks often use part of your name with your birth date, or your customer ID. Their email
        usually says which. Monthly Spend Report never saves the password.
      </Notice>
      <div className="flex flex-wrap items-end gap-3">
        <label className="w-full sm:w-72">
          <span className="label">PDF password</span>
          <input
            className="field"
            type="password"
            name="password"
            required
            maxLength={200}
            autoComplete="off"
          />
        </label>
        <button type="submit" className="btn btn-main">
          Open file
        </button>
      </div>
      <Others count={others}>Try it on</Others>
    </form>
  );
}

function WhichKind({
  others,
  onPick,
}: {
  others: number;
  onPick: (kind: Kind, all: boolean) => void;
}) {
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        const button = (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement;
        onPick(button.value as Kind, new FormData(e.currentTarget).has("all"));
      }}
    >
      <Notice title="Is this a bank account or a credit card?">
        The file does not say, and it decides which rows are money out.
      </Notice>
      <div className="flex flex-wrap gap-2">
        {(["bank", "card"] as const).map((kind) => (
          <button key={kind} type="submit" value={kind} className="btn">
            {KINDS[kind]}
          </button>
        ))}
      </div>
      <Others count={others}>Same for</Others>
    </form>
  );
}

function DetailsForm({ start, onSave }: { start: Details; onSave: (d: Details) => void }) {
  const { meta } = useApp();
  const [d, setD] = useState(start);
  const set = (key: keyof Details) => (e: { target: { value: string } }) =>
    setD({ ...d, [key]: e.target.value });
  const text = (key: keyof Details, label: string, more: object = {}) => (
    <label>
      <span className="label">{label}</span>
      <input className="field" value={d[key]} onChange={set(key)} {...more} />
    </label>
  );
  const others = meta.accounts.filter((a) => a.name !== start.label);
  return (
    <form
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        onSave(d);
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {text("label", "Account name", { required: true, maxLength: 60 })}
        {others.length > 0 && (
          <label>
            <span className="label">Or a saved account</span>
            <select
              className="field"
              value={others.some((a) => a.name === d.label) ? d.label : ""}
              onChange={(e) => {
                const found = others.find((a) => a.name === e.target.value);
                setD({ ...d, label: found?.name ?? start.label, kind: found?.kind ?? start.kind });
              }}
            >
              <option value="">Keep this name</option>
              {others.map((a) => (
                <option key={a.name}>{a.name}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          <span className="label">Type</span>
          <select className="field" value={d.kind} onChange={set("kind")}>
            <option value="bank">{KINDS.bank}</option>
            <option value="card">{KINDS.card}</option>
          </select>
        </label>
        {text("period_start", "Statement starts", { type: "date", required: true })}
        {text("period_end", "Statement ends", { type: "date", required: true, min: d.period_start })}
        {d.kind === "card" && (
          <>
            {text("previous_due", "Previous due", { inputMode: "decimal" })}
            {text("total_due", "Total due", { inputMode: "decimal" })}
            {text("due_date", "Due date", { type: "date" })}
          </>
        )}
      </div>
      {d.kind === "card" && (
        <p className="mt-2 text-sm text-soft">
          With both dues, Monthly Spend Report can check that the statement adds up.
        </p>
      )}
      <button type="submit" className="btn mt-4">
        Update
      </button>
    </form>
  );
}

function Outcome({
  result,
  onMap,
  onDetails,
}: {
  result: Exclude<Result, { status: "needs_password" | "needs_kind" }>;
  onMap: (m: Mapping) => void;
  onDetails: (d: Details) => void;
}) {
  if (result.status === "unsupported")
    return (
      <Notice title="This file cannot be read">
        {sentence(result.message)} Most banks also offer the statement as Excel or CSV.
      </Notice>
    );
  if (result.status === "needs_mapping")
    return (
      <div className="space-y-4">
        <Notice title="Tell Monthly Spend Report which columns to use">{sentence(result.message)}</Notice>
        {result.table.length > 0 && <Mapper table={result.table} start={{}} onApply={onMap} />}
      </div>
    );
  if (result.already_imported)
    return <Notice title="You have already imported this file" />;
  const { start, end } = result.period;
  const full = wholeMonths(start, end);
  return (
    <div className="space-y-4 border-t border-line pt-5">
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
      {(full.start !== start || full.end !== end) && (
        <p className="text-sm">
          If this file covers {dayName(full.start)} to {dayName(full.end)},{" "}
          <button
            type="button"
            className="link font-medium"
            onClick={() =>
              onDetails({ ...detailsOf(result), period_start: full.start, period_end: full.end })
            }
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
        <summary className="text-sm font-medium">Change the name, type or dates</summary>
        <div className="mt-3">
          <DetailsForm start={detailsOf(result)} onSave={onDetails} />
        </div>
      </details>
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
            <th className="px-2 py-2 font-medium sm:px-3">Date</th>
            <th className="px-2 py-2 font-medium sm:px-3">Description</th>
            <th className="px-2 py-2 text-right font-medium sm:px-3">Amount</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-line">
              <td className="px-2 py-2 whitespace-nowrap sm:px-3">{dayName(r.date)}</td>
              <td className="px-2 py-2 wrap-anywhere sm:px-3">{r.description}</td>
              <td className="px-2 py-2 text-right whitespace-nowrap sm:px-3">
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
