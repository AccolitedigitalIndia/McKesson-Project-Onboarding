import type { AdminStaffUser } from "@mckesson/api-types";
import { TextButton } from "@mckesson/ui";
import { useEffect, useState } from "react";
import { ROLE_GRID } from "../../content/staffCopy";
import { ManageRolesDialog } from "./ManageRolesDialog";
import { useAssignmentsOf, useRoles, useStaffPage } from "../../lib/roleAdminApi";

// Administrators only: a page of staff, each with the roles they hold. One call for the people and
// one for all their roles (not one per row). A search box filters on the server; "Manage roles"
// opens a popup to give or take roles, and a change refreshes the grid behind it.
export const PAGE_SIZES = [10, 25, 50] as const;

export const SEARCH_DELAY_MS = 300;

const SELECT_CLASS = "border-slate-20 rounded-md border bg-white px-2 py-1 text-sm";

export function StaffRoleGrid() {
  const [size, setSize] = useState<number>(PAGE_SIZES[0]);
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [managing, setManaging] = useState<AdminStaffUser | null>(null);
  const staff = useStaffPage(page, size, q);
  const roles = useRoles();
  const people = staff.data?.items ?? [];
  const assignments = useAssignmentsOf(people.map((p) => p.uid));

  // The rows on screen belong to the last answer that arrived, not to the page just asked for:
  // while a new page, size or search loads the old rows stay, and the labels must match them.
  const [shown, setShown] = useState<{ page: number; size: number; total: number }>({
    page: 0,
    size: PAGE_SIZES[0],
    total: 0,
  });
  const answered = staff.data !== undefined && !staff.isPlaceholderData;
  const answeredTotal = staff.data?.total ?? 0;
  useEffect(() => {
    if (!answered) return;
    setShown((now) =>
      now.page === page && now.size === size && now.total === answeredTotal
        ? now
        : { page, size, total: answeredTotal },
    );
  }, [answered, page, size, answeredTotal]);

  // A page past the end (the list got shorter, or a search narrowed it): go to the last one.
  useEffect(() => {
    if (!answered || page === 0) return;
    const last = Math.max(1, Math.ceil(answeredTotal / size)) - 1;
    if (page > last) setPage(last);
  }, [answered, page, size, answeredTotal]);

  // Ask the server only after the typing pauses, and start again from the first page.
  useEffect(() => {
    const text = search.trim();
    if (text === q) return;
    const timer = setTimeout(() => {
      setQ(text);
      setPage(0);
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [search, q]);

  const total = shown.total;
  const pages = Math.max(1, Math.ceil(total / shown.size));
  const from = total === 0 ? 0 : shown.page * shown.size + 1;
  const to = Math.min(total, shown.page * shown.size + people.length);
  const loadingPage = staff.isPlaceholderData;

  const roleName = new Map((roles.data?.items ?? []).map((r) => [r.uid, r.group_name]));
  const rolesOf = new Map<string, string[]>();
  for (const a of assignments.data ?? []) {
    const names = rolesOf.get(a.user_uid) ?? [];
    const name = roleName.get(a.group_uid) ?? ROLE_GRID.unknownRole;
    // The same role held in two tenants is one role to the reader: show it once.
    if (!names.includes(name)) names.push(name);
    rolesOf.set(a.user_uid, names.sort());
  }

  const failed = staff.isError || roles.isError || assignments.isError;
  // Nothing to show yet: the table is replaced. When only the roles of a new page are on the way, the
  // table (and the pagination under it, which may hold the keyboard focus) stays and its cells wait.
  const loading = staff.isPending || roles.isPending;
  const rolesLoading = people.length > 0 && assignments.isPending;
  const showPager = !loading && (people.length > 0 || total > 0);

  return (
    <section aria-labelledby="staff-grid-title" className="border-slate-20 mt-10 border-t pt-8">
      <h2 id="staff-grid-title" className="text-xl font-semibold">
        {ROLE_GRID.title}
      </h2>
      <p className="text-slate-80 mt-2 max-w-3xl text-sm">{ROLE_GRID.intro}</p>

      <label
        className="mt-4 flex max-w-xl flex-col gap-1 text-sm font-medium"
        htmlFor="staff-grid-search"
      >
        {ROLE_GRID.searchLabel}
        <input
          id="staff-grid-search"
          type="search"
          autoComplete="off"
          className="border-slate-20 rounded-md border bg-white px-3 py-2 text-sm"
          value={search}
          aria-describedby="staff-grid-search-hint"
          onChange={(e) => setSearch(e.target.value)}
        />
        <span id="staff-grid-search-hint" className="text-slate-80 font-normal">
          {ROLE_GRID.searchHint}
        </span>
      </label>

      {failed && (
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
      )}
      {!failed && loading && (
        <p role="status" className="text-slate-80 mt-4 text-sm">
          {ROLE_GRID.loading}
        </p>
      )}
      {!failed && !loading && people.length === 0 && (
        <p className="text-slate-80 mt-4 text-sm">{q ? ROLE_GRID.noMatch : ROLE_GRID.empty}</p>
      )}
      {!failed && !loading && people.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table
            className="w-full max-w-5xl border-collapse text-left text-sm"
            aria-busy={rolesLoading || loadingPage}
          >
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
                <th scope="col" className="py-2 pr-4 font-semibold">
                  {ROLE_GRID.colRoles}
                </th>
                <th scope="col" className="py-2 font-semibold">
                  {ROLE_GRID.colManage}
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
                    <td className="py-2 pr-4">
                      {rolesLoading ? (
                        <span className="text-slate-80">{ROLE_GRID.loading}</span>
                      ) : held.length === 0 ? (
                        <span className="text-slate-80">{ROLE_GRID.noRoles}</span>
                      ) : (
                        <ul className="flex flex-wrap gap-1">
                          {held.map((name) => (
                            <li key={name} className="bg-slate-10 rounded-full px-2 py-0.5 text-xs">
                              {name}
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                    <td className="py-2">
                      <TextButton
                        aria-label={ROLE_GRID.manageLabel(person.display_name || person.email)}
                        onClick={() => setManaging(person)}
                      >
                        {ROLE_GRID.manage}
                      </TextButton>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {showPager && (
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
            <TextButton
              aria-disabled={shown.page === 0}
              onClick={() => shown.page > 0 && setPage(shown.page - 1)}
            >
              {ROLE_GRID.previous}
            </TextButton>
            <span>{ROLE_GRID.pageLabel(shown.page + 1, pages)}</span>
            <TextButton
              aria-disabled={shown.page + 1 >= pages}
              onClick={() => {
                if (shown.page + 1 >= pages) return;
                // After a failed load the same page is asked for again: that is a retry.
                if (page === shown.page + 1 && staff.isError) void staff.refetch();
                else setPage(shown.page + 1);
              }}
            >
              {ROLE_GRID.next}
            </TextButton>
          </span>
        </div>
      )}

      <ManageRolesDialog
        user={managing}
        roles={{
          status: roles.isError ? "error" : roles.isPending ? "pending" : "ready",
          items: roles.data?.items ?? [],
          retry: () => void roles.refetch(),
        }}
        onClose={() => setManaging(null)}
      />
    </section>
  );
}
