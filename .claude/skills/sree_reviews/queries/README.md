# Queries behind the context documents

Read-only queries for the dev database. They return schema, role and permission names, internal tenant codes and counts:
no user, email or customer rows. Never paste a connection string or a password into these files or into an answer.

To rebuild `knowledge/context/db-schema-snapshot.md` and `access-matrix.md`:

1. For each of `schema_cols.sql`, `schema_cons.sql`, `access_data.sql`: make a folder holding `run_in_dev.sh` and that file
   renamed `q.sql`, then (needs the AKS user role on the dev cluster; `MSYS_NO_PATHCONV=1` in Git Bash)
   `cd <folder> && az aks command invoke -g rg-mckesson-onboarding-account-dev -n aks-mckesson-onboarding-dev --command "bash run_in_dev.sh" --file . --query logs -o tsv > <name>.txt`
   Save the outputs as `schema_cols.txt`, `schema_cons.txt` and `access_data.txt` in one folder.
2. `python .claude/skills/sree_reviews/scripts/gen_context.py db <that folder>`
3. `python .claude/skills/sree_reviews/scripts/gen_context.py code` rebuilds `api-contract-map.md` from the code (no database).

QA has no AKS access for most developers; the documents describe dev. Regenerate after a migration that changes roles,
permissions or tables lands on dev.
