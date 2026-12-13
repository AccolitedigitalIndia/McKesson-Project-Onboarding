import { Alert, Button } from "@mckesson/ui";
import { useRef, useState } from "react";
import { USER_IMPORT } from "../../content/staffCopy";
import { MAX_IMPORT_BYTES, useUserImport, type ImportResult } from "../../lib/passwordUsersApi";

// Dev and QA only (ADR-0009), administrators only: create people from a CSV so they can choose a
// password on /login/ba. The server checks the whole file and creates nobody if any row is wrong.
export const TEMPLATE_URL = "/templates/user-import-template.csv";

function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

export function UserImport() {
  const importUsers = useUserImport();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  // True from the click until the attempt ends, so the file is read and sent only once.
  const [reading, setReading] = useState(false);
  const started = useRef(false); // set at once: state alone is stale for a second submit in the same tick

  async function onSubmit() {
    if (started.current || importUsers.isPending) return;
    setResult(null);
    setMessage(null);
    if (!file) {
      setMessage(USER_IMPORT.chooseFile);
      return;
    }
    if (file.size > MAX_IMPORT_BYTES) {
      setMessage(USER_IMPORT.tooLarge);
      return;
    }
    started.current = true;
    setReading(true);
    try {
      const csv = await readText(file);
      const outcome = await importUsers.mutateAsync(csv);
      if (outcome.ok) {
        setResult(outcome);
        setFile(null);
        if (input.current) input.current.value = "";
      } else if (outcome.status === 422 && outcome.problems.length > 0) {
        setResult(outcome);
      } else if (outcome.status === 404) {
        setMessage(USER_IMPORT.unavailable);
      } else if (outcome.status === 403 || outcome.status === 401) {
        setMessage(USER_IMPORT.forbidden);
      } else if (outcome.status === 413) {
        setMessage(USER_IMPORT.tooLarge);
      } else if (outcome.status === 415) {
        setMessage(USER_IMPORT.notCsv);
      } else {
        setMessage(USER_IMPORT.failed);
      }
    } catch {
      setMessage(USER_IMPORT.failed);
    } finally {
      started.current = false;
      setReading(false);
      importUsers.reset(); // the file holds dates of birth and answers: keep none of it
    }
  }

  const busy = reading || importUsers.isPending;

  return (
    <section aria-labelledby="user-import-title" className="border-slate-20 mt-10 border-t pt-8">
      <h2 id="user-import-title" className="text-xl font-semibold">
        {USER_IMPORT.title}
      </h2>
      <p className="text-slate-80 mt-2 max-w-3xl text-sm">{USER_IMPORT.intro}</p>
      <p className="mt-3 text-sm">
        <a href={TEMPLATE_URL} download className="text-link underline">
          {USER_IMPORT.templateLink}
        </a>
      </p>
      <p className="text-slate-80 mt-1 max-w-3xl text-sm">{USER_IMPORT.templateHelp}</p>
      <form
        className="mt-4 flex max-w-xl flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          void onSubmit();
        }}
      >
        <label className="flex flex-col gap-1 text-sm font-medium" htmlFor="user-import-file">
          {USER_IMPORT.fileLabel}
          <input
            id="user-import-file"
            ref={input}
            type="file"
            accept=".csv,text/csv"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setResult(null);
              setMessage(null);
            }}
          />
        </label>
        <div>
          <Button type="submit" aria-disabled={busy}>
            {busy ? USER_IMPORT.submitting : USER_IMPORT.submit}
          </Button>
        </div>
      </form>
      {message && (
        <div className="mt-4 max-w-xl">
          <Alert id="user-import-message">{message}</Alert>
        </div>
      )}
      {result?.ok && (
        <p role="status" className="mt-4 text-sm font-medium">
          {USER_IMPORT.done(result.created, result.exists)}
        </p>
      )}
      {result && !result.ok && (
        <div role="alert" className="mt-4 max-w-3xl text-sm">
          <p className="font-medium">{USER_IMPORT.rejectedTitle}</p>
          <ul className="mt-2 list-disc pl-5">
            {result.problems.map((p, i) => (
              <li key={`${p.line}-${p.column}-${i}`}>
                {USER_IMPORT.problem(p.line, p.column, p.message)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
