import type { AdminRole, AdminStaffUser } from "@mckesson/api-types";
import { Alert, Button, Modal, TextButton } from "@mckesson/ui";
import { useState } from "react";
import { ROLE_ADMIN } from "../../content/staffCopy";
import {
  RoleAdminError,
  useAssignments,
  useAssignRole,
  useRevokeRole,
} from "../../lib/roleAdminApi";

// Administrators only (the server checks `roles.manage` on every call): a popup to see the roles a
// staff member holds, give one or take one away. The roles list comes from the grid.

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

function PersonRoles({ user, roles }: { user: AdminStaffUser; roles: AdminRole[] }) {
  const assignments = useAssignments(user.uid);
  const assign = useAssignRole();
  const revoke = useRevokeRole();
  const [pick, setPick] = useState("");
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);

  if (assignments.isPending) {
    return (
      <p role="status" className="text-slate-80 text-sm">
        {ROLE_ADMIN.loading}
      </p>
    );
  }
  if (assignments.isError) {
    return (
      <div className="flex items-center gap-3">
        <p role="alert" className="text-error-text text-sm">
          {ROLE_ADMIN.loadFailed}
        </p>
        <TextButton onClick={() => void assignments.refetch()}>{ROLE_ADMIN.retry}</TextButton>
      </div>
    );
  }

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
    <div>
      {held.length === 0 ? (
        <p className="text-slate-80 text-sm">{ROLE_ADMIN.noRoles}</p>
      ) : (
        <ul className="divide-y divide-slate-200 text-sm">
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
          className="mt-4 flex flex-wrap items-end gap-3"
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
        <div className="mt-4">
          <Alert id="role-admin-notice" type={notice.type}>
            {notice.text}
          </Alert>
        </div>
      )}
    </div>
  );
}

export function ManageRolesDialog({
  user,
  roles,
  onClose,
}: {
  /** The person being managed; null keeps the dialog closed. */
  user: AdminStaffUser | null;
  roles: AdminRole[];
  onClose: () => void;
}) {
  return (
    <Modal
      open={user !== null}
      onClose={onClose}
      title={user ? ROLE_ADMIN.rolesTitle(user.display_name || user.email) : ""}
      align="start"
    >
      {/* Mounted only while open and keyed by person, so a notice never outlives the dialog. */}
      {user && (
        <>
          <PersonRoles key={user.uid} user={user} roles={roles} />
          <div className="flex justify-end">
            <Button type="button" onClick={onClose}>
              {ROLE_ADMIN.close}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}
