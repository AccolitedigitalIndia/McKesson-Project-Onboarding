import type { AdminRole, AdminStaffUser } from "@mckesson/api-types";
import { Alert, Button, TextButton } from "@mckesson/ui";
import { useState } from "react";
import { ROLE_ADMIN } from "../../content/staffCopy";
import {
  PAGE_LIMIT,
  RoleAdminError,
  useAssignments,
  useAssignRole,
  useRevokeRole,
  useRoles,
  useStaffList,
} from "../../lib/roleAdminApi";

// Administrators only (the server checks `roles.manage` on every call): choose a staff member, see
// the roles they hold, give one or take one away.

const SELECT_CLASS = "border-slate-20 rounded-md border bg-white px-3 py-2 text-sm";

function who(user: AdminStaffUser): string {
  return user.display_name ? `${user.display_name} (${user.email})` : user.email;
}

// What a failed call says: one sentence per error code the service gives, else by status.
function messageFor(error: unknown): string {
  if (!(error instanceof RoleAdminError)) return ROLE_ADMIN.failed;
  if (error.code && error.code in ROLE_ADMIN.errors) return ROLE_ADMIN.errors[error.code]!;
  if (error.status === 401 || error.status === 403) return ROLE_ADMIN.forbidden;
  if (error.status === 502 || error.status === 503) return ROLE_ADMIN.unavailable;
  return ROLE_ADMIN.failed;
}

function LoadFailed({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="mt-3 flex items-center gap-3">
      <p role="alert" className="text-error-text text-sm">
        {ROLE_ADMIN.loadFailed}
      </p>
      <TextButton onClick={onRetry}>{ROLE_ADMIN.retry}</TextButton>
    </div>
  );
}

function PersonRoles({ user, roles }: { user: AdminStaffUser; roles: AdminRole[] }) {
  const assignments = useAssignments(user.uid);
  const assign = useAssignRole();
  const revoke = useRevokeRole();
  const [pick, setPick] = useState("");
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);

  if (assignments.isPending) {
    return (
      <p role="status" className="text-slate-80 mt-4 text-sm">
        {ROLE_ADMIN.loading}
      </p>
    );
  }
  if (assignments.isError) return <LoadFailed onRetry={() => void assignments.refetch()} />;

  const roleByUid = new Map(roles.map((role) => [role.uid, role]));
  const held = assignments.data.items;
  const heldRoleUids = new Set(held.map((a) => a.group_uid));
  // Staff roles that are active and not held yet: the service refuses customer-contact roles.
  const available = roles.filter(
    (role) => role.role_type === "internal" && !heldRoleUids.has(role.uid),
  );
  const busy = assign.isPending || revoke.isPending;

  async function onAdd() {
    if (busy) return;
    const role = roleByUid.get(pick);
    if (!role) {
      setNotice({ type: "error", text: ROLE_ADMIN.chooseRole });
      return;
    }
    setNotice(null);
    try {
      await assign.mutateAsync({ userUid: user.uid, roleUid: role.uid });
      setPick("");
      setNotice({ type: "success", text: ROLE_ADMIN.added(role.group_name) });
    } catch (error) {
      setNotice({ type: "error", text: messageFor(error) });
    }
  }

  async function onRemove(assignmentUid: string, roleName: string) {
    if (busy) return;
    setNotice(null);
    try {
      await revoke.mutateAsync({ assignmentUid, userUid: user.uid });
      setNotice({ type: "success", text: ROLE_ADMIN.removed(roleName) });
    } catch (error) {
      setNotice({ type: "error", text: messageFor(error) });
    }
  }

  return (
    <div className="mt-4">
      <h3 className="text-base font-semibold">{ROLE_ADMIN.rolesTitle(who(user))}</h3>
      {held.length === 0 ? (
        <p className="text-slate-80 mt-2 text-sm">{ROLE_ADMIN.noRoles}</p>
      ) : (
        <ul className="mt-2 max-w-xl divide-y divide-slate-200 text-sm">
          {held.map((assignment) => {
            const role = roleByUid.get(assignment.group_uid);
            // A role that is no longer active is not in the list of active roles: still removable.
            const name = role?.group_name ?? assignment.group_uid;
            return (
              <li key={assignment.uid} className="flex items-center justify-between gap-4 py-2">
                <span>
                  <span className="font-medium">{name}</span>
                  {role?.description ? (
                    <span className="text-slate-80 block">{role.description}</span>
                  ) : null}
                </span>
                <TextButton
                  aria-label={ROLE_ADMIN.removeLabel(name, who(user))}
                  aria-disabled={busy}
                  onClick={() => void onRemove(assignment.uid, name)}
                >
                  {ROLE_ADMIN.remove}
                </TextButton>
              </li>
            );
          })}
        </ul>
      )}

      {available.length === 0 ? (
        <p className="text-slate-80 mt-4 text-sm">{ROLE_ADMIN.nothingToAdd}</p>
      ) : (
        <form
          className="mt-4 flex max-w-xl flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            void onAdd();
          }}
        >
          <label className="flex flex-col gap-1 text-sm font-medium" htmlFor="role-admin-add">
            {ROLE_ADMIN.addLabel}
            <select
              id="role-admin-add"
              className={SELECT_CLASS}
              value={pick}
              onChange={(e) => {
                setPick(e.target.value);
                setNotice(null);
              }}
            >
              <option value="">{ROLE_ADMIN.addPlaceholder}</option>
              {available.map((role) => (
                <option key={role.uid} value={role.uid}>
                  {role.group_name}
                </option>
              ))}
            </select>
          </label>
          <Button type="submit" aria-disabled={busy}>
            {assign.isPending ? ROLE_ADMIN.adding : ROLE_ADMIN.add}
          </Button>
        </form>
      )}

      {notice && (
        <div className="mt-4 max-w-xl">
          <Alert id="role-admin-notice" type={notice.type}>
            {notice.text}
          </Alert>
        </div>
      )}
    </div>
  );
}

export function RoleManagement() {
  const staff = useStaffList();
  const roles = useRoles();
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState("");

  const people = staff.data?.items ?? [];
  const needle = filter.trim().toLowerCase();
  const matches = needle
    ? people.filter((p) => `${p.display_name} ${p.email}`.toLowerCase().includes(needle))
    : people;
  // The chosen person stays in the list while a filter hides them, so the form never changes under
  // the administrator.
  const chosen = people.find((p) => p.uid === selected) ?? null;
  const options = chosen && !matches.includes(chosen) ? [chosen, ...matches] : matches;

  return (
    <section aria-labelledby="role-admin-title" className="border-slate-20 mt-10 border-t pt-8">
      <h2 id="role-admin-title" className="text-xl font-semibold">
        {ROLE_ADMIN.title}
      </h2>
      <p className="text-slate-80 mt-2 max-w-3xl text-sm">{ROLE_ADMIN.intro}</p>

      {staff.isPending || roles.isPending ? (
        <p role="status" className="text-slate-80 mt-4 text-sm">
          {ROLE_ADMIN.loading}
        </p>
      ) : staff.isError || roles.isError ? (
        <LoadFailed
          onRetry={() => {
            if (staff.isError) void staff.refetch();
            if (roles.isError) void roles.refetch();
          }}
        />
      ) : people.length === 0 ? (
        <p className="text-slate-80 mt-4 text-sm">{ROLE_ADMIN.noStaff}</p>
      ) : (
        <>
          <div className="mt-4 flex max-w-xl flex-col gap-4">
            <label className="flex flex-col gap-1 text-sm font-medium" htmlFor="role-admin-filter">
              {ROLE_ADMIN.filterLabel}
              <input
                id="role-admin-filter"
                type="search"
                className={SELECT_CLASS}
                value={filter}
                aria-describedby="role-admin-filter-hint"
                onChange={(e) => setFilter(e.target.value)}
              />
              <span id="role-admin-filter-hint" className="text-slate-80 font-normal">
                {ROLE_ADMIN.filterHint}
              </span>
            </label>
            <label className="flex flex-col gap-1 text-sm font-medium" htmlFor="role-admin-person">
              {ROLE_ADMIN.staffLabel}
              <select
                id="role-admin-person"
                className={SELECT_CLASS}
                value={selected}
                onChange={(e) => setSelected(e.target.value)}
              >
                <option value="">{ROLE_ADMIN.staffPlaceholder}</option>
                {options.map((person) => (
                  <option key={person.uid} value={person.uid}>
                    {who(person)}
                  </option>
                ))}
              </select>
            </label>
            {needle && matches.length === 0 && (
              <p className="text-slate-80 text-sm">{ROLE_ADMIN.noMatch}</p>
            )}
            {staff.data && staff.data.total > PAGE_LIMIT && (
              <p className="text-slate-80 text-sm">
                {ROLE_ADMIN.partialList(people.length, staff.data.total)}
              </p>
            )}
          </div>
          {chosen && roles.data && (
            <PersonRoles key={chosen.uid} user={chosen} roles={roles.data.items} />
          )}
        </>
      )}
    </section>
  );
}
