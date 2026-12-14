import { TextButton } from "@mckesson/ui";
import { useState } from "react";
import { ROLE_GRID } from "../../content/staffCopy";
import { useAssignmentsOf, useRoles, useStaffPage } from "../../lib/roleAdminApi";

// Administrators only: a page of staff, each with the roles they hold. One call for the people and
// one for all their roles (not one per row); changing a role in the editor below refreshes it.
export const PAGE_SIZES = [10, 25, 50] as const;

const SELECT_CLASS = "border-slate-20 rounded-md border bg-white px-2 py-1 text-sm";

export function StaffRoleGrid() {
  const [size, setSize] = useState<number>(PAGE_SIZES[0]);
  const [page, setPage] = useState(0);
  const staff = useStaffPage(page, size);
  const roles = useRoles();
  const people = staff.data?.items ?? [];
  const assignments = useAssignmentsOf(people.map((p) => p.uid));

  const total = staff.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / size));
  const from = total === 0 ? 0 : page * size + 1;
  const to = Math.min(total, page * size + people.length);

  const roleName = new Map((roles.data?.items ?? []).map((r) => [r.uid, r.group_name]));
  const rolesOf = new Map<string, string[]>();
  for (const a of assignments.data ?? []) {
    const names = rolesOf.get(a.user_uid) ?? [];
    names.push(roleName.get(a.group_uid) ?? ROLE_GRID.unknownRole);
    rolesOf.set(a.user_uid, names.sort());
  }

  const failed = staff.isError || roles.isError || assignments.isError;
  const loading =
    staff.isPending || roles.isPending || (people.length > 0 && assignments.isPending);

  return (
    <section aria-labelledby="staff-grid-title" className="border-slate-20 mt-10 border-t pt-8">
      <h2 id="staff-grid-title" className="text-xl font-semibold">
        {ROLE_GRID.title}
      </h2>
      <p className="text-slate-80 mt-2 max-w-3xl text-sm">{ROLE_GRID.intro}</p>

      {failed ? (
        <div className="mt-3 flex items-center gap-3">
          <p role="alert" className="text-error-text text-sm">
            {ROLE_GRID.loadFailed}
          </p>
          <TextButton
            onClick={() => {
              if (staff.isError) void staff.refetch();
              if (roles.isError) void roles.refetch();
              if (assignments.isError) void assignments.refetch();
            }}
          >
            {ROLE_GRID.retry}
          </TextButton>
        </div>
      ) : loading ? (
        <p role="status" className="text-slate-80 mt-4 text-sm">
          {ROLE_GRID.loading}
        </p>
      ) : people.length === 0 ? (
        <p className="text-slate-80 mt-4 text-sm">{ROLE_GRID.empty}</p>
      ) : (
        <>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full max-w-5xl border-collapse text-left text-sm">
              <caption className="sr-only">{ROLE_GRID.caption}</caption>
              <thead>
                <tr className="border-slate-20 border-b">
                  <th scope="col" className="py-2 pr-4 font-semibold">
                    {ROLE_GRID.colName}
                  </th>
                  <th scope="col" className="py-2 pr-4 font-semibold">
                    {ROLE_GRID.colEmail}
                  </th>
                  <th scope="col" className="py-2 pr-4 font-semibold">
                    {ROLE_GRID.colStatus}
                  </th>
                  <th scope="col" className="py-2 font-semibold">
                    {ROLE_GRID.colRoles}
                  </th>
                </tr>
              </thead>
              <tbody>
                {people.map((person) => {
                  const held = rolesOf.get(person.uid) ?? [];
                  return (
                    <tr key={person.uid} className="border-slate-20 border-b align-top">
                      <th scope="row" className="py-2 pr-4 font-medium">
                        {person.display_name || person.email}
                      </th>
                      <td className="py-2 pr-4">{person.email}</td>
                      <td className="py-2 pr-4">
                        {ROLE_GRID.status[person.status] ?? person.status}
                      </td>
                      <td className="py-2">
                        {held.length === 0 ? (
                          <span className="text-slate-80">{ROLE_GRID.noRoles}</span>
                        ) : (
                          <ul className="flex flex-wrap gap-1">
                            {held.map((name, i) => (
                              <li
                                key={`${name}-${i}`}
                                className="bg-slate-10 rounded-full px-2 py-0.5 text-xs"
                              >
                                {name}
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex max-w-5xl flex-wrap items-center justify-between gap-3 text-sm">
            <label className="flex items-center gap-2" htmlFor="staff-grid-size">
              {ROLE_GRID.rowsLabel}
              <select
                id="staff-grid-size"
                className={SELECT_CLASS}
                value={size}
                onChange={(e) => {
                  setSize(Number(e.target.value));
                  setPage(0);
                }}
              >
                {PAGE_SIZES.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <span aria-live="polite">{ROLE_GRID.range(from, to, total)}</span>
            <span className="flex items-center gap-4">
              <TextButton aria-disabled={page === 0} onClick={() => page > 0 && setPage(page - 1)}>
                {ROLE_GRID.previous}
              </TextButton>
              <span>{ROLE_GRID.pageLabel(page + 1, pages)}</span>
              <TextButton
                aria-disabled={page + 1 >= pages}
                onClick={() => page + 1 < pages && setPage(page + 1)}
              >
                {ROLE_GRID.next}
              </TextButton>
            </span>
          </div>
        </>
      )}
    </section>
  );
}
