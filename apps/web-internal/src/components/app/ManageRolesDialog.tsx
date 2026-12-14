import type { AdminRole, AdminStaffUser } from "@mckesson/api-types";
import { Alert, Button, Modal, TextButton } from "@mckesson/ui";
import { useEffect, useState } from "react";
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
  if (error.code && Object.hasOwn(ROLE_ADMIN.errors, error.code)) {
    return ROLE_ADMIN.errors[error.code]!;
  }
  if (error.status === 401 || error.status === 403) return ROLE_ADMIN.forbidden;
  if (error.status === 502 || error.status === 503) return ROLE_ADMIN.unavailable;
  return ROLE_ADMIN.failed;
}

/** How the list of roles stands: the dialog cannot name or offer a role before it is "ready". */
export type RolesState = {
  status: "pending" | "error" | "ready";
  items: AdminRole[];
  retry: () => void;
};

function PersonRoles({ user, roles }: { user: AdminStaffUser; roles: RolesState }) {
  const assignments = useAssignments(user.uid);
  const assign = useAssignRole();
  const revoke = useRevokeRole();
  const [pick, setPick] = useState("");
  // The assignment whose removal is waiting for a yes: a role is never taken away by one click.
  const [confirming, setConfirming] = useState<string | null>(null);
  // Where the keyboard focus goes next, by element id: a button that has just disappeared (Remove
  // when the question opens, "Yes, remove" after the answer) would otherwise drop it to the page.
  const [focusId, setFocusId] = useState<string | null>(null);
  useEffect(() => {
    if (focusId === null) return;
    document.getElementById(focusId)?.focus();
    setFocusId(null);
  }, [focusId]);
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);

  if (assignments.isPending || roles.status === "pending") {
    return (
      <p role="status" className="text-slate-80 text-sm">
        {ROLE_ADMIN.loading}
      </p>
    );
  }
  if (assignments.isError || roles.status === "error") {
    return (
      <div className="flex items-center gap-3">
        <p role="alert" className="text-error-text text-sm">
          {ROLE_ADMIN.loadFailed}
        </p>
        <TextButton
          onClick={() => {
            if (assignments.isError) void assignments.refetch();
            if (roles.status === "error") roles.retry();
          }}
        >
          {ROLE_ADMIN.retry}
        </TextButton>
      </div>
    );
  }

  const roleByUid = new Map(roles.items.map((role) => [role.uid, role]));
  const held = assignments.data.items;
  const heldRoleUids = new Set(held.map((a) => a.group_uid));
  // Staff roles that are active and not held yet: the service refuses customer-contact roles.
  const available = roles.items.filter(
    (role) => role.is_active && role.role_type === "internal" && !heldRoleUids.has(role.uid),
  );
  const busy = assign.isPending || revoke.isPending;

  async function onAdd() {
    if (busy) return;
    // Only a role that is still on offer: the list may have changed since it was chosen.
    const role = available.find((r) => r.uid === pick);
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
    setConfirming(null);
    setFocusId("role-admin-list"); // the buttons are gone now: do not leave the focus on the page
    try {
      await revoke.mutateAsync({ assignmentUid, userUid: user.uid });
      setNotice({ type: "success", text: ROLE_ADMIN.removed(roleName) });
    } catch (error) {
      setNotice({ type: "error", text: messageFor(error) });
    }
    setFocusId("role-admin-list");
  }

  return (
    <div id="role-admin-list" tabIndex={-1} className="outline-none">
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
                  {role && !role.is_active ? (
                    <span className="text-slate-80"> ({ROLE_ADMIN.inactive})</span>
                  ) : null}
                  {role?.description ? (
                    <span className="text-slate-80 block">{role.description}</span>
                  ) : null}
                </span>
                {confirming === assignment.uid ? (
                  <span
                    role="group"
                    aria-labelledby={`role-confirm-q-${assignment.uid}`}
                    className="flex items-center gap-3"
                  >
                    <span id={`role-confirm-q-${assignment.uid}`}>
                      {ROLE_ADMIN.confirmRemove(name)}
                    </span>
                    <TextButton
                      id={`role-confirm-yes-${assignment.uid}`}
                      aria-label={ROLE_ADMIN.confirmYesLabel(name, who(user))}
                      aria-disabled={busy}
                      onClick={() => void onRemove(assignment.uid, name)}
                    >
                      {ROLE_ADMIN.confirmYes}
                    </TextButton>
                    <TextButton
                      aria-label={ROLE_ADMIN.confirmNoLabel(name, who(user))}
                      onClick={() => {
                        setConfirming(null);
                        setFocusId(`role-remove-${assignment.uid}`);
                      }}
                    >
                      {ROLE_ADMIN.confirmNo}
                    </TextButton>
                  </span>
                ) : (
                  <TextButton
                    id={`role-remove-${assignment.uid}`}
                    aria-label={ROLE_ADMIN.removeLabel(name, who(user))}
                    aria-disabled={busy}
                    onClick={() => {
                      setNotice(null);
                      setConfirming(assignment.uid);
                      setFocusId(`role-confirm-yes-${assignment.uid}`);
                    }}
                  >
                    {ROLE_ADMIN.remove}
                  </TextButton>
                )}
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
  roles: RolesState;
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
