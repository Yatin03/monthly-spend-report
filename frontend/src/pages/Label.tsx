import { Undo2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { post, useApi, type Labelled, type Unlabelled } from "../api";
import { dayName, fromPaise, toPaise } from "../money";
import { AccountName, Amount, Drill, Loading, useApp } from "../ui";

const NEW = "+";
const payments = (count: number) => `${count} ${count === 1 ? "payment" : "payments"}`;
const fieldId = (group: Unlabelled) => `label-${group.ids[0]}`;

export function LabelPage() {
  const { refresh } = useApp();
  const { data, error, reload } = useApi<Unlabelled[]>("label");
  const [shown, setShown] = useState(50);
  const [last, setLast] = useState<{ name: string; done: Labelled }>();
  const [problem, setProblem] = useState("");
  if (!data) return <Loading error={error} />;
  const count = data.reduce((sum, g) => sum + g.ids.length, 0);
  const total = data.reduce((sum, g) => sum + toPaise(g.amount), 0n);

  async function run(action: () => Promise<void>) {
    setProblem("");
    try {
      await action();
    } catch (e) {
      setProblem((e as Error).message);
    }
    reload();
    refresh();
  }

  const save = (group: Unlabelled, at: number, category: string) =>
    run(async () => {
      const done = await post<Labelled>("label", { ids: group.ids, category });
      setLast({ name: group.name, done });
      // This row is about to go, so the keyboard moves on to the next one.
      const next = data[at + 1] ?? data[at - 1];
      if (next) document.getElementById(fieldId(next))?.focus();
    });

  const undo = (done: Labelled) =>
    run(async () => {
      await post("label/undo", done);
      setLast(undefined);
    });

  return (
    <div className="space-y-5">
      <div role="status" className={last ? "sticky top-3 z-10" : "sr-only"}>
        {last && (
          <div className="panel flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3 shadow-lg">
            <p className="min-w-0 text-sm break-words">
              <span className="font-semibold">{last.name}</span>: {payments(last.done.ids.length)}{" "}
              now in <span className="font-semibold">{last.done.category}</span>
            </p>
            <button type="button" className="btn" onClick={() => undo(last.done)}>
              <Undo2 size={16} aria-hidden="true" /> Undo
            </button>
          </div>
        )}
      </div>
      {problem && (
        <p role="alert" className="text-sm font-medium text-warn">
          {problem}
        </p>
      )}
      <section className="panel" aria-labelledby="label-h">
        {data.length === 0 ? (
          <>
            <h2 id="label-h">Everything has a category</h2>
            <p className="mt-2 text-soft">New payments the app does not know will show here.</p>
          </>
        ) : (
          <>
            <h2 id="label-h">
              {payments(count)} without a category, <Amount value={fromPaise(total)} /> in total
            </h2>
            <p className="mt-1 mb-3 max-w-2xl text-sm text-soft">
              Choose a category and it is saved at once, for every payment with that name and for
              future imports. Payments without a name are listed one by one.
            </p>
            <ul>
              {data.slice(0, shown).map((g, at) => (
                <li
                  key={g.ids[0]}
                  className="grid items-center gap-x-5 gap-y-2 border-t border-line py-3 sm:grid-cols-[minmax(0,1fr)_auto_13rem]"
                >
                  <div className="min-w-0">
                    <p className="font-medium break-words">{g.named ? g.name : g.description}</p>
                    <p className="mt-0.5 text-sm text-soft">
                      {!g.named
                        ? `No name given, ${dayName(g.last)}`
                        : g.ids.length === 1
                          ? dayName(g.last)
                          : `${payments(g.ids.length)}, last on ${dayName(g.last)}`}
                    </p>
                    <p className="mt-0.5 flex flex-wrap gap-x-3 text-sm">
                      {g.accounts.map((a) => (
                        <AccountName key={a} name={a} />
                      ))}
                    </p>
                  </div>
                  <span className="sm:text-right">
                    {g.amount.startsWith("-") && (
                      <span className="mr-3 text-sm text-soft">refunded</span>
                    )}
                    <Drill value={g.amount} title={g.name} query={{ ids: g.ids.join() }} />
                  </span>
                  <Picker
                    id={fieldId(g)}
                    label={`Category for ${g.named ? g.name : `${g.description}, ${dayName(g.last)}`}`}
                    onPick={(category) => save(g, at, category)}
                  />
                </li>
              ))}
            </ul>
            {data.length > shown && (
              <button type="button" className="btn mt-3" onClick={() => setShown(shown + 100)}>
                Show more ({data.length - shown} left)
              </button>
            )}
          </>
        )}
      </section>
    </div>
  );
}

function Picker({
  id,
  label,
  onPick,
}: {
  id: string;
  label: string;
  onPick: (category: string) => Promise<void>;
}) {
  const { meta } = useApp();
  const [value, setValue] = useState("");
  const [typed, setTyped] = useState("");

  // If saving fails the row stays, so it goes back to asking.
  const pick = (category: string) => onPick(category).then(() => setValue(""));

  function add(event: FormEvent) {
    event.preventDefault();
    void pick(typed.trim());
  }

  if (value === NEW)
    return (
      <form onSubmit={add} className="flex gap-2">
        <input
          id={id}
          className="field min-w-0"
          aria-label={label.replace("Category", "New category")}
          placeholder="New category"
          autoFocus
          required
          maxLength={60}
          pattern=".*\S.*"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => e.key === "Escape" && setValue("")}
        />
        <button type="submit" className="btn btn-main">
          Save
        </button>
      </form>
    );
  return (
    <select
      id={id}
      className="field"
      aria-label={label}
      value={value}
      onChange={(e) => {
        setValue(e.target.value);
        if (e.target.value !== NEW) void pick(e.target.value);
      }}
    >
      <option value="" disabled>
        Choose a category
      </option>
      {meta.categories
        .filter((c) => c !== "Uncategorised")
        .map((c) => (
          <option key={c}>{c}</option>
        ))}
      <option value={NEW}>New category…</option>
    </select>
  );
}
