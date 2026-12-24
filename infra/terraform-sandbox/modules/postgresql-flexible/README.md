# postgresql-flexible

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/40-platform`.

Built-in standards:

- private access only: the server sits in a delegated subnet with a private DNS zone, public access off;
- version, SKU, storage, backup retention and high availability from tfvars;
- databases from a list (dev: `onboard`);
- admin password through a write-only attribute, from an ephemeral input (a GitHub environment secret), so it
  is never stored in state. On dev's imported server Terraform does not touch the password. A new server
  (`administrator_login` set) must also set `administrator_password_version`, which makes the password required
  at plan time;
- sign-in methods from settings: admin password on and Entra ID off by default (`password_auth_enabled`,
  `active_directory_auth_enabled`, `tenant_id`). Turning Entra on also needs an Entra administrator on the
  server, which this module does not create yet; keep the password on until that works;
- `prevent_destroy`, plus diagnostic settings to Log Analytics.

The `azurerm` 5.x provider supports PostgreSQL 18 (dev runs 18).
