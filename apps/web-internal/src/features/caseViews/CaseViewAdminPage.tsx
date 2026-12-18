import type { CaseViewDetail, CaseViewField } from "@mckesson/api-types";
import { Alert, Button, TextField, TextButton } from "@mckesson/ui";
import { useEffect, useRef, useState } from "react";
import { CASE_VIEWS } from "../../content/caseViewCopy";
import {
  CaseViewError,
  useCaseViewDetail,
  useCaseViews,
  usePublish,
  useSaveDraft,
} from "../../lib/caseViewApi";

// Administrators only (the server checks `roles.manage` on every call). The editor works on the
// draft: it starts from the draft if there is one, else from the published version.

const SELECT_CLASS = "border-slate-20 rounded-md border bg-white px-3 py-2 text-sm";

function messageFor(error: unknown): string {
  if (!(error instanceof CaseViewError)) return CASE_VIEWS.failed;
  if (error.code && Object.hasOwn(CASE_VIEWS.errors, error.code)) {
    return CASE_VIEWS.errors[error.code]!;
  }
  if (error.status === 401 || error.status === 403) return CASE_VIEWS.forbidden;
  if (error.status === 502 || error.status === 503) return CASE_VIEWS.unavailable;
  return CASE_VIEWS.failed;
}

type Notice = { type: "success" | "error"; text: string };

function Editor({ detail }: { detail: CaseViewDetail }) {
  const source = detail.draft ?? detail.published;
  const [name, setName] = useState(source?.name ?? "");
  const [header, setHeader] = useState<string[]>(source?.header_fields ?? []);
  const [keys, setKeys] = useState<string[]>(source?.fields.map((f) => f.key) ?? []);
  const [pick, setPick] = useState("");
  const [dirty, setDirty] = useState(false);
  // Edits made so far, and whether there are unsaved ones: the effect below must not replace them.
  const edits = useRef(0);
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;
  const [notice, setNotice] = useState<Notice | null>(null);
  const save = useSaveDraft(detail.code);
  const publish = usePublish(detail.code);

  // The template changed on the server (a save, a publish): start again from it, unless the admin
  // has edited since they clicked Save (that work is not lost).
  const serverVersion = `${detail.draft?.version_no ?? 0}/${detail.published?.version_no ?? 0}`;
  useEffect(() => {
    if (dirtyRef.current) return;
    const next = detail.draft ?? detail.published;
    setName(next?.name ?? "");
    setHeader(next?.header_fields ?? []);
    setKeys(next?.fields.map((f) => f.key) ?? []);
    setDirty(false);
  }, [detail.code, serverVersion]);

  const known = new Map<string, CaseViewField>();
  for (const f of [...detail.addable_fields, ...(source?.fields ?? [])]) known.set(f.key, f);
  const offered = detail.addable_fields.filter((f) => !keys.includes(f.key));
  const touch = () => {
    edits.current += 1;
    setDirty(true);
    setNotice(null);
  };
  const move = (index: number, by: -1 | 1) => {
    const next = [...keys];
    const target = index + by;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target]!, next[index]!];
    setKeys(next);
    touch();
  };
  const busy = save.isPending || publish.isPending;

  async function onSave() {
    const saved = edits.current;
    try {
      await save.mutateAsync({ name: name.trim(), header_fields: header, fields: keys });
      if (edits.current === saved) setDirty(false); // edited while saving: still unsaved
      setNotice({ type: "success", text: CASE_VIEWS.saved });
    } catch (error) {
      setNotice({ type: "error", text: messageFor(error) });
    }
  }
  async function onPublish() {
    try {
      await publish.mutateAsync();
      setNotice({ type: "success", text: CASE_VIEWS.published });
    } catch (error) {
      setNotice({ type: "error", text: messageFor(error) });
    }
  }

  return (
    <div className="mt-6 flex flex-col gap-6">
      <p className="text-slate-80 text-sm">
        {CASE_VIEWS.roles}: {detail.roles.join(", ") || "-"}
      </p>
      {source ? (
        <p className="text-slate-80 text-sm">
          {CASE_VIEWS.version(source.version_no, source.status)}
        </p>
      ) : null}
      <TextField
        id="case-view-name"
        label={CASE_VIEWS.nameLabel}
        value={name}
        maxLength={120}
        onChange={(e) => {
          setName(e.target.value);
          touch();
        }}
      />
      <fieldset>
        <legend className="text-sm font-semibold">{CASE_VIEWS.headerTitle}</legend>
        <p className="text-slate-80 mb-2 text-sm">{CASE_VIEWS.headerHelp}</p>
        {detail.header_options.map((option) => (
          <label key={option} className="mr-6 inline-flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={header.includes(option)}
              onChange={(e) => {
                setHeader(
                  e.target.checked ? [...header, option] : header.filter((h) => h !== option),
                );
                touch();
              }}
            />
            {CASE_VIEWS.headerLabels[option] ?? option}
          </label>
        ))}
      </fieldset>
      <section aria-labelledby="case-view-fields">
        <h2 id="case-view-fields" className="text-sm font-semibold">
          {CASE_VIEWS.fieldsTitle}
        </h2>
        <p className="text-slate-80 mb-2 text-sm">{CASE_VIEWS.fieldsHelp}</p>
        {keys.length === 0 ? (
          <p className="text-slate-80 text-sm">{CASE_VIEWS.noFields}</p>
        ) : (
          <ol className="flex flex-col gap-2">
            {keys.map((key, index) => (
              <li
                key={key}
                className="border-slate-20 flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm"
              >
                <span>{known.get(key)?.label ?? key}</span>
                <span className="flex gap-3">
                  <TextButton disabled={index === 0} onClick={() => move(index, -1)}>
                    {CASE_VIEWS.up}
                  </TextButton>
                  <TextButton disabled={index === keys.length - 1} onClick={() => move(index, 1)}>
                    {CASE_VIEWS.down}
                  </TextButton>
                  <TextButton
                    onClick={() => {
                      setKeys(keys.filter((k) => k !== key));
                      touch();
                    }}
                  >
                    {CASE_VIEWS.remove}
                  </TextButton>
                </span>
              </li>
            ))}
          </ol>
        )}
        <div className="mt-3 flex items-center gap-3">
          <label htmlFor="case-view-add" className="sr-only">
            {CASE_VIEWS.addLabel}
          </label>
          <select
            id="case-view-add"
            className={SELECT_CLASS}
            value={pick}
            onChange={(e) => setPick(e.target.value)}
          >
            <option value="">{CASE_VIEWS.addPlaceholder}</option>
            {offered.map((f) => (
              <option key={f.key} value={f.key}>
                {f.label}
              </option>
            ))}
          </select>
          <Button
            variant="secondary"
            disabled={pick === ""}
            onClick={() => {
              setKeys([...keys, pick]);
              setPick("");
              touch();
            }}
          >
            {CASE_VIEWS.add}
          </Button>
        </div>
      </section>
      {notice ? (
        <Alert type={notice.type}>{notice.text}</Alert>
      ) : dirty ? (
        <p role="status" className="text-slate-80 text-sm">
          {CASE_VIEWS.unsaved}
        </p>
      ) : null}
      <div className="flex gap-3">
        <Button disabled={busy || name.trim() === ""} onClick={() => void onSave()}>
          {CASE_VIEWS.save}
        </Button>
        <Button
          variant="secondary"
          disabled={busy || dirty || detail.draft === null}
          onClick={() => void onPublish()}
        >
          {CASE_VIEWS.publish}
        </Button>
      </div>
      {detail.draft === null && !dirty ? (
        <p className="text-slate-80 text-sm">{CASE_VIEWS.noDraft}</p>
      ) : null}
    </div>
  );
}

export function CaseViewAdminPage() {
  const list = useCaseViews();
  const [code, setCode] = useState<string | null>(null);
  const detail = useCaseViewDetail(code);

  useEffect(() => {
    if (code === null && list.data?.[0]) setCode(list.data[0].code);
  }, [code, list.data]);

  if (list.isPending) {
    return (
      <p role="status" className="text-slate-80 mt-2 text-sm">
        {CASE_VIEWS.loading}
      </p>
    );
  }
  if (list.isError) {
    return (
      <div className="mt-2 flex items-center gap-3">
        <p role="alert" className="text-error-text text-sm">
          {messageFor(list.error)}
        </p>
        <TextButton onClick={() => void list.refetch()}>{CASE_VIEWS.retry}</TextButton>
      </div>
    );
  }
  return (
    <div className="mt-4">
      <label htmlFor="case-view-pick" className="mr-3 text-sm font-semibold">
        {CASE_VIEWS.pick}
      </label>
      <select
        id="case-view-pick"
        className={SELECT_CLASS}
        value={code ?? ""}
        onChange={(e) => setCode(e.target.value)}
      >
        {list.data.map((v) => (
          <option key={v.code} value={v.code}>
            {v.name}
            {v.has_draft ? ` - ${CASE_VIEWS.hasDraft}` : ""}
          </option>
        ))}
      </select>
      {detail.isPending ? (
        <p role="status" className="text-slate-80 mt-4 text-sm">
          {CASE_VIEWS.loading}
        </p>
      ) : detail.isError ? (
        <div className="mt-4 flex items-center gap-3">
          <p role="alert" className="text-error-text text-sm">
            {messageFor(detail.error)}
          </p>
          <TextButton onClick={() => void detail.refetch()}>{CASE_VIEWS.retry}</TextButton>
        </div>
      ) : (
        <Editor key={detail.data.code} detail={detail.data} />
      )}
    </div>
  );
}
