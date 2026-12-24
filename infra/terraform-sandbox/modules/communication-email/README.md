# communication-email

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/40-platform`.

Azure Communication Services, an Email Communication Service and an Azure-managed email domain, linked so the
apps can send email. `email_enabled` switches the email part on. Dev's ACS has no linked domain today, so it cannot send; dev keeps
`email_enabled = false` for the import, and switching it on is a separate change. Data location from tfvars (it is
fixed at creation).

The connection string is not handled by Terraform; it goes into Key Vault by hand until the apps move to
managed-identity auth.
