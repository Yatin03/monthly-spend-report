import { useRef, useState, type FormEvent } from "react";
import { post, type BackupContents } from "../api";
import { periodName } from "../money";
import { useApp } from "../ui";

export const PASSWORD_FIELD = "backup-password";
const SHORTEST = 8;
const things = (count: number, one: string) => `${count} ${one}${count === 1 ? "" : "s"}`;

const Problem = ({ children }: { children: string }) =>
  children && (
    <p role="alert" className="mt-3 text-sm font-medium text-warn">
      {children}
    </p>
  );

export function Backup() {
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState("");
  const [problem, setProblem] = useState("");
  const differs = again !== "" && again !== password;

  async function make(event: FormEvent) {
    event.preventDefault();
    setProblem("");
    setLink("");
    setBusy(true);
    try {
      const { token } = await post<{ token: string }>("backup", { password });
      const url = `/api/backup/${token}`;
      const save = document.createElement("a");
      save.href = url;
      save.download = "";
      save.click();
      setLink(url);
      setPassword("");
      setAgain("");
    } catch (e) {
      setProblem((e as Error).message);
    }
    setBusy(false);
  }

  return (
    <section className="panel" aria-labelledby="backup-h">
      <h2 id="backup-h">Make a backup</h2>
      <p className="mt-1 max-w-2xl text-sm text-soft">
        Saves everything here in one encrypted file: transactions, labels, notes and rules. The app
        never keeps this password. Without it, nobody can open the file, including you.
      </p>
      <form onSubmit={make} className="mt-4 flex flex-wrap items-end gap-3">
        <label className="w-full sm:w-64">
          <span className="label">New password, {SHORTEST} characters or more</span>
          <input
            id={PASSWORD_FIELD}
            type="password"
            className="field"
            autoComplete="new-password"
            required
            minLength={SHORTEST}
            maxLength={200}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <label className="w-full sm:w-64">
          <span className="label">Same password again</span>
          <input
            type="password"
            className="field"
            autoComplete="new-password"
            required
            maxLength={200}
            aria-invalid={differs}
            aria-describedby="backup-differs"
            value={again}
            onChange={(e) => setAgain(e.target.value)}
          />
        </label>
        <button
          type="submit"
          className="btn"
          disabled={busy || password.length < SHORTEST || again !== password}
        >
          {busy ? "Making it…" : "Make a backup"}
        </button>
      </form>
      <p id="backup-differs" role="status" className="text-sm">
        {differs && <span className="mt-3 block text-warn">The passwords are not the same yet.</span>}
        {link && (
          <span className="mt-3 block">
            The backup is ready. Keep a copy somewhere other than this Mac.{" "}
            <a href={link} download className="link">
              Save it again
            </a>
          </span>
        )}
      </p>
      <Problem>{problem}</Problem>
    </section>
  );
}

const describe = (c: BackupContents) =>
  c.transactions === 0
    ? "no transactions"
    : `${things(c.transactions, "transaction")} from ${things(c.accounts, "account")}` +
      (c.start && `, ${periodName(c.start, c.end)}`);

export function Restore() {
  const { refresh } = useApp();
  const form = useRef<HTMLFormElement>(null);
  const [found, setFound] = useState<{ backup: BackupContents; now: BackupContents }>();
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function send(replace: boolean) {
    const body = new FormData(form.current!);
    body.set("replace", String(replace));
    setProblem("");
    setDone("");
    setBusy(true);
    try {
      const answer = await post<{ backup: BackupContents; now: BackupContents }>("restore", body);
      if (replace) {
        setDone(`Restored ${describe(answer.backup)}.`);
        setFound(undefined);
        form.current?.reset();
        refresh();
      } else setFound(answer);
    } catch (e) {
      setFound(undefined);
      setProblem((e as Error).message);
    }
    setBusy(false);
  }

  return (
    <section className="panel" aria-labelledby="restore-h">
      <h2 id="restore-h">Restore a backup</h2>
      <p className="mt-1 max-w-2xl text-sm text-soft">
        Puts back everything as it was when the backup was made, on this Mac or another one. You see
        what is in the file before anything changes.
      </p>
      <form
        ref={form}
        onSubmit={(e) => {
          e.preventDefault();
          void send(false);
        }}
        onChange={() => {
          setFound(undefined);
          setProblem("");
        }}
        className="mt-4 flex flex-wrap items-end gap-3"
      >
        <label className="w-full sm:w-64">
          <span className="label">Backup file</span>
          <input type="file" name="file" required className="field py-1.5 text-sm" />
        </label>
        <label className="w-full sm:w-64">
          <span className="label">Its password</span>
          <input
            type="password"
            name="password"
            className="field"
            autoComplete="off"
            required
            maxLength={200}
          />
        </label>
        <button type="submit" className="btn" disabled={busy}>
          {busy ? "Working…" : "Check this backup"}
        </button>
      </form>
      <div role="status" className="text-sm">
        {found && (
          <div className="mt-4 rounded-lg bg-sunk p-4">
            <p>
              <span className="font-semibold">In the backup:</span> {describe(found.backup)}
            </p>
            <p className="mt-1">
              <span className="font-semibold">Here now:</span> {describe(found.now)}
            </p>
            <p className="mt-3">
              Restoring replaces everything here now, including labels, notes and rules.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" className="btn" onClick={() => setFound(undefined)}>
                Keep what is here
              </button>
              <button
                type="button"
                className="btn border-warn text-warn"
                disabled={busy}
                onClick={() => send(true)}
              >
                Replace it with the backup
              </button>
            </div>
          </div>
        )}
        {done && <p className="mt-3 font-semibold">{done}</p>}
      </div>
      <Problem>{problem}</Problem>
    </section>
  );
}
