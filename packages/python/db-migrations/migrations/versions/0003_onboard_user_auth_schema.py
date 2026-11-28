# ruff: noqa: E501
"""onboard schema: tenant, user, user_addon_info, auth_group, auth_permission,
auth_group_permission, user_permission

The user authentication and authorization schema (ER diagram and DDL reviewed
for E5), in its own ``onboard`` schema so it neither touches nor depends on
``customers`` / ``customer_users``.

Standard columns, on every table:

    uid            uuid, primary key (gen_random_uuid())
    created_at     timestamptz, set on insert
    updated_at     timestamptz, kept current by the onboard.set_updated_at trigger
    created_by     uuid, foreign key to onboard."user"(uid)
    updated_by     uuid, foreign key to onboard."user"(uid)
    retention_days integer, how long the row is kept (NULL = no limit)

``created_by`` / ``updated_by`` are nullable: seed rows, first-login rows and
system jobs have no acting user. Setting them is the application's job; the
database only guarantees that a value refers to a real user.

Foreign key columns are named ``<table>_uid`` (``tenant_uid``, ``user_uid``, ...)
because they point at the ``uid`` column.

The internal tenant (McKesson) has a fixed, reserved uid. Nothing else can be
internal, it cannot be deleted, renumbered or disabled, and an internal user
can only belong to it (composite foreign keys, no extra CHECK needed).

The system user is seeded right after it, also with a reserved uid: the maximum UUID
(RFC 9562 "Max UUID"), which ``gen_random_uuid()`` can never produce and which stands
apart from the reserved tenant uids. Work no person did (background jobs, timers,
integrations, the workflow engine) is recorded against it, so a table that requires
``created_by`` and ``updated_by`` NOT NULL has a user to point at. It is internal and ``disabled``: it
can never sign in and is never offered as an assignee, and the foreign keys do not look at
the status. It belongs to the internal tenant (migration 0005 turns ``user.tenant_uid`` into
a ``user_tenant`` row for every user). Its ``created_by`` is empty, like the seed tenant.

Each statement is executed on its own: asyncpg does not accept several commands
in one call.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_INTERNAL_TENANT_UID = "00000000-0000-0000-0000-000000000001"
# The maximum UUID. A frozen copy of constants.SYSTEM_USER_UID: migrations never import the app code.
_SYSTEM_USER_UID = "ffffffff-ffff-ffff-ffff-ffffffffffff"

# Created in this order (tables first, then the audit foreign keys and triggers).
_TABLES = [
    "tenant",
    '"user"',
    "user_addon_info",
    "auth_group",
    "auth_permission",
    "auth_group_permission",
    "user_permission",
]

_COMMON_COLUMNS = """  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  created_by     uuid,
  updated_by     uuid,
  retention_days integer"""

_UPGRADE = [
    "CREATE SCHEMA IF NOT EXISTS onboard",
    """
CREATE FUNCTION onboard.set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$
""",
    # --- tenant ---------------------------------------------------------------------------
    """
CREATE TABLE onboard.tenant (
  uid         uuid        NOT NULL DEFAULT gen_random_uuid(),
  tenant_code varchar(25) NOT NULL,
  tenant_type text        NOT NULL,
  name        text        NOT NULL,
  status      text        NOT NULL DEFAULT 'active',
@COMMON@,
  CONSTRAINT tenant_pk                 PRIMARY KEY (uid),
  CONSTRAINT tenant_code_uk            UNIQUE (tenant_code),
  CONSTRAINT tenant_uid_type_uk        UNIQUE (uid, tenant_type),
  CONSTRAINT tenant_code_format_ck     CHECK (tenant_code ~ '^[A-Z][A-Z0-9_]{1,24}$'),
  CONSTRAINT tenant_type_ck            CHECK (tenant_type IN ('internal', 'external')),
  CONSTRAINT tenant_status_ck          CHECK (status IN ('active', 'disabled')),
  CONSTRAINT tenant_retention_days_ck  CHECK (retention_days IS NULL OR retention_days > 0),
  -- the reserved uid is always the internal tenant, and nothing else can be internal
  CONSTRAINT tenant_reserved_uid_ck    CHECK ((uid = '@INTERNAL@') = (tenant_type = 'internal')),
  -- the internal tenant can never be disabled
  CONSTRAINT tenant_internal_active_ck CHECK (uid <> '@INTERNAL@' OR status = 'active')
)
""",
    # the internal tenant cannot be deleted or renumbered
    """
CREATE FUNCTION onboard.tenant_protect_internal() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.uid = '@INTERNAL@' THEN
    RAISE EXCEPTION 'The internal tenant cannot be deleted or renumbered';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$
""",
    """
CREATE TRIGGER tenant_protect_internal
  BEFORE DELETE OR UPDATE OF uid ON onboard.tenant
  FOR EACH ROW EXECUTE FUNCTION onboard.tenant_protect_internal()
""",
    # --- user -----------------------------------------------------------------------------
    """
CREATE TABLE onboard."user" (
  uid           uuid        NOT NULL DEFAULT gen_random_uuid(),
  user_type     text        NOT NULL,
  tenant_uid    uuid        NOT NULL,
  idp_issuer    text,
  idp_user_id   text,
  email         text        NOT NULL,
  display_name  text        NOT NULL,
  status        text        NOT NULL DEFAULT 'active',
  last_login_at timestamptz,
@COMMON@,
  CONSTRAINT user_pk                PRIMARY KEY (uid),
  -- target of the composite foreign keys from user_addon_info and user_permission
  CONSTRAINT user_uid_type_uk       UNIQUE (uid, user_type),
  CONSTRAINT user_idp_uk            UNIQUE (idp_issuer, idp_user_id),
  CONSTRAINT user_type_ck           CHECK (user_type IN ('internal', 'external')),
  CONSTRAINT user_status_ck         CHECK (status IN ('active', 'disabled')),
  CONSTRAINT user_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- the issuer and the id are set together or not at all
  CONSTRAINT user_idp_pair_ck       CHECK ((idp_issuer IS NULL) = (idp_user_id IS NULL)),
  -- keeps internal users on the internal tenant and external users off it
  CONSTRAINT user_tenant_fk         FOREIGN KEY (tenant_uid, user_type)
    REFERENCES onboard.tenant (uid, tenant_type)
)
""",
    'CREATE INDEX user_tenant_idx ON onboard."user" (tenant_uid)',
    'CREATE INDEX user_email_idx  ON onboard."user" (lower(email))',
    # --- user_addon_info ------------------------------------------------------------------
    """
CREATE TABLE onboard.user_addon_info (
  uid               uuid        NOT NULL DEFAULT gen_random_uuid(),
  user_uid          uuid        NOT NULL,
  user_type         text        NOT NULL DEFAULT 'external',
  okta_login        text        NOT NULL,
  okta_status       text,
  okta_created_at   timestamptz,
  okta_activated_at timestamptz,
  last_synced_at    timestamptz,
  sync_state        text        NOT NULL DEFAULT 'pending',
  sync_error        text,
  is_primary        boolean     NOT NULL DEFAULT false,
@COMMON@,
  CONSTRAINT user_addon_info_pk                PRIMARY KEY (uid),
  -- one row per user
  CONSTRAINT user_addon_info_user_uk           UNIQUE (user_uid),
  CONSTRAINT user_addon_info_type_ck           CHECK (user_type = 'external'),
  CONSTRAINT user_addon_info_sync_ck           CHECK (sync_state IN ('pending', 'synced', 'failed')),
  CONSTRAINT user_addon_info_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT user_addon_info_user_fk           FOREIGN KEY (user_uid, user_type)
    REFERENCES onboard."user" (uid, user_type) ON DELETE CASCADE
)
""",
    # --- auth_group -----------------------------------------------------------------------
    """
CREATE TABLE onboard.auth_group (
  uid         uuid    NOT NULL DEFAULT gen_random_uuid(),
  group_name  text    NOT NULL,
  description text,
  is_active   boolean NOT NULL DEFAULT true,
@COMMON@,
  CONSTRAINT auth_group_pk                PRIMARY KEY (uid),
  CONSTRAINT auth_group_name_uk           UNIQUE (group_name),
  CONSTRAINT auth_group_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # --- auth_permission ------------------------------------------------------------------
    """
CREATE TABLE onboard.auth_permission (
  uid         uuid    NOT NULL DEFAULT gen_random_uuid(),
  code        text    NOT NULL,
  description text,
  is_active   boolean NOT NULL DEFAULT true,
@COMMON@,
  CONSTRAINT auth_permission_pk                PRIMARY KEY (uid),
  CONSTRAINT auth_permission_code_uk           UNIQUE (code),
  CONSTRAINT auth_permission_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    # --- auth_group_permission ------------------------------------------------------------
    """
CREATE TABLE onboard.auth_group_permission (
  uid            uuid NOT NULL DEFAULT gen_random_uuid(),
  group_uid      uuid NOT NULL,
  permission_uid uuid NOT NULL,
@COMMON@,
  CONSTRAINT auth_group_permission_pk                PRIMARY KEY (uid),
  CONSTRAINT auth_group_permission_pair_uk           UNIQUE (group_uid, permission_uid),
  CONSTRAINT auth_group_permission_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- deleting a group removes its mappings
  CONSTRAINT auth_group_permission_group_fk          FOREIGN KEY (group_uid)
    REFERENCES onboard.auth_group (uid) ON DELETE CASCADE,
  -- a mapped permission cannot be deleted: deactivate it instead
  CONSTRAINT auth_group_permission_permission_fk     FOREIGN KEY (permission_uid)
    REFERENCES onboard.auth_permission (uid)
)
""",
    "CREATE INDEX auth_group_permission_permission_idx ON onboard.auth_group_permission (permission_uid)",
    # --- user_permission ------------------------------------------------------------------
    """
CREATE TABLE onboard.user_permission (
  uid            uuid NOT NULL DEFAULT gen_random_uuid(),
  user_uid       uuid NOT NULL,
  permission_uid uuid NOT NULL,
  user_type      text NOT NULL DEFAULT 'internal',
@COMMON@,
  CONSTRAINT user_permission_pk                PRIMARY KEY (uid),
  CONSTRAINT user_permission_pair_uk           UNIQUE (user_uid, permission_uid),
  CONSTRAINT user_permission_type_ck           CHECK (user_type = 'internal'),
  CONSTRAINT user_permission_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  CONSTRAINT user_permission_user_fk           FOREIGN KEY (user_uid, user_type)
    REFERENCES onboard."user" (uid, user_type) ON DELETE CASCADE,
  CONSTRAINT user_permission_permission_fk     FOREIGN KEY (permission_uid)
    REFERENCES onboard.auth_permission (uid)
)
""",
    "CREATE INDEX user_permission_permission_idx ON onboard.user_permission (permission_uid)",
]

# created_by / updated_by -> user.uid on every table. These are added after all the
# tables exist because tenant and user point at each other (both columns are nullable,
# so the seed tenant below needs no user).
for _table in _TABLES:
    _name = _table.strip('"')
    for _column in ("created_by", "updated_by"):
        _UPGRADE.append(
            f"ALTER TABLE onboard.{_table} ADD CONSTRAINT {_name}_{_column}_fk "
            f'FOREIGN KEY ({_column}) REFERENCES onboard."user" (uid)'
        )
    _UPGRADE.append(
        f"CREATE TRIGGER {_name}_set_updated_at BEFORE UPDATE ON onboard.{_table} "
        "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()"
    )

# McKesson: the reserved internal tenant. Customer tenants get generated uids.
_UPGRADE.append(
    "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) "
    "VALUES ('@INTERNAL@', 'MCKESSON', 'internal', 'McKesson')"
)

# The system user: who the system itself acts as. Internal, so it belongs to the internal tenant;
# disabled, so it can never sign in. ``.invalid`` never resolves (RFC 2606).
_UPGRADE.append(
    'INSERT INTO onboard."user" (uid, user_type, tenant_uid, email, display_name, status) '
    "VALUES ('@SYSTEM_USER@', 'internal', '@INTERNAL@', 'workflow-engine@system.invalid', "
    "'Workflow engine', 'disabled')"
)

# Reverse order. The tenant <-> user audit foreign keys go first so either table can be dropped.
_DOWNGRADE = [
    "DROP TABLE onboard.user_permission",
    "DROP TABLE onboard.auth_group_permission",
    "DROP TABLE onboard.auth_permission",
    "DROP TABLE onboard.auth_group",
    "DROP TABLE onboard.user_addon_info",
    "ALTER TABLE onboard.tenant DROP CONSTRAINT tenant_created_by_fk",
    "ALTER TABLE onboard.tenant DROP CONSTRAINT tenant_updated_by_fk",
    'DROP TABLE onboard."user"',
    "DROP TABLE onboard.tenant",
    "DROP FUNCTION onboard.tenant_protect_internal()",
    "DROP FUNCTION onboard.set_updated_at()",
    "DROP SCHEMA onboard",
]


def _sql(statement: str) -> str:
    return (
        statement.replace("@COMMON@", _COMMON_COLUMNS)
        .replace("@INTERNAL@", _INTERNAL_TENANT_UID)
        .replace("@SYSTEM_USER@", _SYSTEM_USER_UID)
    )


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(_sql(statement))


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(_sql(statement))
