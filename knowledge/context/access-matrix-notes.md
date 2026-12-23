# Access matrix: pending changes from open PRs

Hand-written; not generated, not CI-checked. Read next to `access-matrix.md` (which is the dev database as it is today).
Remove an entry once its PR is merged and `access-matrix.md` is regenerated. State when written: 2026-12-22.

## PR 167 (MPL-1265) `ROLE_0005`: Release 1 permission sheet (open, pending sign-off by the function leads)

Maps these permissions, so until it merges these roles hold nothing in the database beyond what earlier revisions gave them:

| Role | Permissions ROLE_0005 would map |
|---|---|
| `onboarding.specialist` | `queue.view_own`, `document.review`, `envelope.void_request`, `invitation.resend` |
| `onboarding.team_lead` | the specialist's four plus `queue.view_team`, `task.reassign`, `envelope.void_approve`, `validation.override`, `case.view_cross_team` |
| `credit.team_lead` | `validation.override`, `case.view_cross_team` |

Dependency with PR 156 (`VIS_0001`, `case.view_all_in_tenant`): VIS_0001 maps that code to `onboarding.team_lead` and
`portal.admin` only where the role already holds a permission, so on a database where ROLE_0005 is the first to map them
(production) the code is skipped. ROLE_0005 (or the matrix module it is generated from) must include it for both roles, or
those users sign in with only their own cases. Check the order: VIS_0001, then ROLE_0005, must end with both holding it.

Known holes in that sheet (not this branch's bugs):

- Three actions have no permission code yet: edit for customer, validate GPO packet, build SAP account.
- Regulatory roles do not exist in the database.
- The matrix is a proposal; the permission matrix in `mckesson_db.permission_matrix` may differ until sign-off.

How to use it in a review: a role or route reported as "no role holds this permission" for one of the codes above is
expected until PR 167 merges; a diff that maps the same role/permission pairs in another migration is a duplicate
(single mapping source: one revision per role set).
