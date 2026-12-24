# communication-email

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/40-platform`.

Azure Communication Services, an Email Communication Service and an Azure-managed email domain, linked so the
apps can send email. `email_enabled` switches the email part on (on in sandbox). Data location from tfvars (it is
fixed at creation). Logs to Log Analytics (`diagnostics_enabled`).

The connection string is not handled by Terraform; it goes into Key Vault by hand until the apps move to
managed-identity auth.
