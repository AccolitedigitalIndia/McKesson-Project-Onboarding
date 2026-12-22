import type { AdminPermission, AdminRole } from "@mckesson/api-types";
import { Alert, Button, TextButton, TextField } from "@mckesson/ui";
import { useMemo, useState } from "react";
import { PERMISSIONS_ADMIN as T } from "../../content/permissionsCopy";
import {
  RoleAdminError,
  useCreatePermission,
  usePermissions,
  useRolePermissions,
  useRoles,
  useSaveRolePermissions,
  useSetPermissionActive,
} from "../../lib/roleAdminApi";

// Administrators only (the server checks `roles.manage` on every call; the page only asks).

const SELECT_CLASS = "border-slate-20 rounded-md border bg-white px-3 py-2 text-sm";

// The permission an administrator must never lose through this page: without it nobody can open
// the admin pages or their proxy again (only a migration could give it back).
const LOCKOUT_CODE = "roles.manage";
const ADMIN_ROLE = "portal.admin";

type Notice = { type: "success" | "error"; text: string };

function messageFor(error: unknown): string {
  if (!(error instanceof RoleAdminError)) return T.failed;
  if (error.code && Object.hasOwn(T.errors, error.code)) return T.errors[error.code]!;
  if (error.status === 401) return T.signedOut;
  if (error.status === 403) return T.forbidden;
  if (error.status === 502 || error.status === 503) return T.unavailable;
  return T.failed;
}

function PermissionList({ permissions }: { permissions: AdminPermission[] }) {
  const [q, setQ] = useState("");
  const setActive = useSetPermissionActive();
  const [notice, setNotice] = useState<Notice | null>(null);
  const [reason, setReason] = useState("");
  const text = q.trim().toLowerCase();
  const shown = permissions.filter(
    (p) =>
      text === "" ||
      p.code.toLowerCase().includes(text) ||
      (p.description ?? "").toLowerCase().includes(text),
  );
  return (
    <section aria-labelledby="perm-list" className="mt-6">
      <h2 id="perm-list" className="text-lg font-semibold">
        {T.listTitle}
      </h2>
      <div className="mt-2 max-w-sm">
        <TextField
          id="perm-search"
          label={T.searchLabel}
          placeholder={T.searchPlaceholder}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </div>
      <div className="mt-2 max-w-xl">
        <TextField
          id="perm-switch-reason"
          label={T.reasonSwitchLabel}
          helperText={T.reasonHelp}
          value={reason}
          maxLength={500}
          onChange={(e) => setReason(e.target.value)}
        />
      </div>
      {notice ? <Alert type={notice.type}>{notice.text}</Alert> : null}
      {shown.length === 0 ? (
        <p className="text-slate-80 mt-3 text-sm">{T.none}</p>
      ) : (
        <table className="mt-3 w-full text-left text-sm">
          <thead>
            <tr className="border-slate-20 border-b">
              <th className="py-2 pr-4 font-semibold">{T.colCode}</th>
              <th className="py-2 pr-4 font-semibold">{T.colDescription}</th>
              <th className="py-2 font-semibold">{T.colActive}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((p) => (
              <tr key={p.uid} className="border-slate-20 border-b">
                <td className="py-2 pr-4 font-mono">{p.code}</td>
                <td className="py-2 pr-4">{p.description ?? ""}</td>
                <td className="py-2">
                  <span className="mr-3">{p.is_active ? T.statusActive : T.statusInactive}</span>
                  <TextButton
                    aria-label={`${p.code}: ${p.is_active ? T.switchOff : T.switchOn}`}
                    disabled={
                      setActive.isPending ||
                      reason.trim() === "" ||
                      (p.is_active && p.code === LOCKOUT_CODE)
                    }
                    onClick={() => {
                      setNotice(null);
                      setActive.mutate(
                        { uid: p.uid, isActive: !p.is_active, reason: reason.trim() },
                        {
                          onSuccess: () => setReason(""),
                          onError: (e) => setNotice({ type: "error", text: messageFor(e) }),
                        },
                      );
                    }}
                  >
                    {p.is_active ? T.switchOff : T.switchOn}
                  </TextButton>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function AddPermission() {
  const [code, setCode] = useState("");
  const [description, setDescription] = useState("");
  const [reason, setReason] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  const create = useCreatePermission();
  const onAdd = () => {
    setNotice(null);
    create.mutate(
      { code: code.trim().toLowerCase(), description: description.trim(), reason: reason.trim() },
      {
        onSuccess: () => {
          setCode("");
          setDescription("");
          setReason("");
          setNotice({ type: "success", text: T.added });
        },
        onError: (e) => setNotice({ type: "error", text: messageFor(e) }),
      },
    );
  };
  return (
    <section aria-labelledby="perm-add" className="mt-8">
      <h2 id="perm-add" className="text-lg font-semibold">
        {T.addTitle}
      </h2>
      <div className="mt-2 grid max-w-xl gap-3">
        <TextField
          id="perm-code"
          label={T.codeLabel}
          helperText={T.codeHelp}
          value={code}
          maxLength={100}
          onChange={(e) => setCode(e.target.value)}
        />
        <TextField
          id="perm-description"
          label={T.descriptionLabel}
          value={description}
          maxLength={200}
          onChange={(e) => setDescription(e.target.value)}
        />
        <TextField
          id="perm-add-reason"
          label={T.reasonAddLabel}
          helperText={T.reasonHelp}
          value={reason}
          maxLength={500}
          onChange={(e) => setReason(e.target.value)}
        />
        {notice ? <Alert type={notice.type}>{notice.text}</Alert> : null}
        <div>
          <Button
            disabled={create.isPending || code.trim() === "" || reason.trim() === ""}
            onClick={onAdd}
          >
            {T.add}
          </Button>
        </div>
      </div>
    </section>
  );
}

function RoleEditor({
  role,
  permissions,
  carriedUids,
}: {
  role: AdminRole;
  permissions: AdminPermission[];
  carriedUids: string[];
}) {
  const save = useSaveRolePermissions();
  const [selected, setSelected] = useState<Set<string>>(() => new Set(carriedUids));
  const [reason, setReason] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  const server = useMemo(() => new Set(carriedUids), [carriedUids]);
  const dirty = selected.size !== server.size || [...selected].some((uid) => !server.has(uid));

  const toggle = (uid: string) => {
    const next = new Set(selected);
    if (next.has(uid)) next.delete(uid);
    else next.add(uid);
    setSelected(next);
    setNotice(null);
  };
  // An inactive permission the role carries on the server stays listed (so it can be taken away
  // and put back before saving); inactive ones it does not carry are not offered.
  const offered = permissions.filter((p) => p.is_active || server.has(p.uid));
  return (
    <div className="mt-3">
      <ul className="grid gap-1 sm:grid-cols-2">
        {offered.map((p) => {
          const locked = role.group_name === ADMIN_ROLE && p.code === LOCKOUT_CODE;
          return (
            <li key={p.uid}>
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={selected.has(p.uid)}
                  disabled={locked}
                  onChange={() => toggle(p.uid)}
                />
                <span>
                  <span className="font-mono">{p.code}</span>
                  {p.is_active ? "" : ` (${T.inactiveNote})`}
                  {locked ? ` (${T.lockedNote})` : ""}
                  {p.description ? <span className="text-slate-80"> – {p.description}</span> : null}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      <p role="status" className="text-slate-80 mt-3 text-sm">
        {T.carried(selected.size, offered.length)}
        {dirty ? ` · ${T.unsaved}` : ""}
      </p>
      <div className="mt-3 max-w-xl">
        <TextField
          id="perm-role-reason"
          label={T.reasonRoleLabel}
          helperText={T.reasonHelp}
          value={reason}
          maxLength={500}
          onChange={(e) => setReason(e.target.value)}
        />
      </div>
      {notice ? <Alert type={notice.type}>{notice.text}</Alert> : null}
      <div className="mt-3">
        <Button
          disabled={save.isPending || !dirty || reason.trim() === ""}
          onClick={() => {
            setNotice(null);
            save.mutate(
              { roleUid: role.uid, permissionUids: [...selected], reason: reason.trim() },
              {
                onSuccess: () => {
                  setReason("");
                  setNotice({ type: "success", text: T.saved });
                },
                onError: (e) => setNotice({ type: "error", text: messageFor(e) }),
              },
            );
          }}
        >
          {T.save}
        </Button>
      </div>
    </div>
  );
}

function RolePermissions({
  roles,
  permissions,
}: {
  roles: AdminRole[];
  permissions: AdminPermission[];
}) {
  const [roleUid, setRoleUid] = useState("");
  const role = roles.find((r) => r.uid === roleUid) ?? null;
  const carried = useRolePermissions(role ? role.uid : null);
  const carriedUids = useMemo(
    () => (carried.data ? carried.data.items.map((i) => i.permission_uid) : []),
    [carried.data],
  );
  return (
    <section aria-labelledby="perm-role" className="mt-8">
      <h2 id="perm-role" className="text-lg font-semibold">
        {T.assignTitle}
      </h2>
      <label htmlFor="perm-role-pick" className="mt-2 block text-sm font-medium">
        {T.roleLabel}
      </label>
      <select
        id="perm-role-pick"
        className={SELECT_CLASS}
        value={roleUid}
        onChange={(e) => setRoleUid(e.target.value)}
      >
        <option value="">{T.rolePlaceholder}</option>
        {roles.map((r) => (
          <option key={r.uid} value={r.uid}>
            {r.group_name}
            {r.role_type === "external" ? ` (${T.externalNote})` : ""}
            {r.is_active ? "" : ` (${T.inactiveNote})`}
          </option>
        ))}
      </select>
      {role && carried.isPending ? (
        <p role="status" className="text-slate-80 mt-3 text-sm">
          {T.loading}
        </p>
      ) : null}
      {role && carried.isError ? <Alert type="error">{messageFor(carried.error)}</Alert> : null}
      {role && carried.data ? (
        // Keyed by role only: a refetch that changes what the server holds neither drops the ticks nor
        // the "saved" notice (dirty is worked out against the server list as it is now).
        <RoleEditor
          key={role.uid}
          role={role}
          permissions={permissions}
          carriedUids={carriedUids}
        />
      ) : null}
    </section>
  );
}

export function PermissionsAdminPage() {
  const permissions = usePermissions();
  const roles = useRoles();
  if (permissions.isPending || roles.isPending) {
    return (
      <p role="status" className="text-slate-80 mt-4 text-sm">
        {T.loading}
      </p>
    );
  }
  if (permissions.isError || roles.isError) {
    return (
      <div className="mt-4 flex items-center gap-3">
        <p role="alert" className="text-error-text text-sm">
          {messageFor(permissions.error ?? roles.error) === T.failed
            ? T.loadFailed
            : messageFor(permissions.error ?? roles.error)}
        </p>
        <TextButton
          onClick={() => {
            void permissions.refetch();
            void roles.refetch();
          }}
        >
          {T.retry}
        </TextButton>
      </div>
    );
  }
  return (
    <>
      <PermissionList permissions={permissions.data.items} />
      <AddPermission />
      <RolePermissions roles={roles.data.items} permissions={permissions.data.items} />
    </>
  );
}
