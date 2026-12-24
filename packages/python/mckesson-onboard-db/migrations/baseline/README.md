# Baseline schema

The schema as the 72 earlier revisions (`0001` to `WF24_0001`, kept in `../archive/`) left it, in two files that the
revision `BASE_0001` runs in this order (a third file, `0003_reference_data.sql`, is the rows every environment has,
loaded by `BASE_0002`; `sql_script.py` splits these files into statements):

1. `0001_tables.sql`: schemas, the `btree_gist` extension, functions, tables, constraints (primary, unique, check,
   exclusion, foreign keys) and triggers.
2. `0002_indexes.sql`: every index created with `CREATE INDEX` / `CREATE UNIQUE INDEX`.

Every statement is fully qualified (`schema.name`), so a file does not depend on `search_path`. A change to the schema
after the baseline is a new revision, never an edit of these files.
