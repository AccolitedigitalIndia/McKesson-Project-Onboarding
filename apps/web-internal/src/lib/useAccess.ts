import { useQuery } from "@tanstack/react-query";
import { ACCESS_QUERY_KEY, loadAccess } from "./access";

/** The signed-in staff member's access data, one query for every screen that needs it (the nav,
 *  the console page and its session hook share the key, so it is one request). Route guards are
 *  not components: they call `loadAccess` directly. */
export function useAccess() {
  return useQuery({ queryKey: ACCESS_QUERY_KEY, queryFn: () => loadAccess(), staleTime: 30_000 });
}
