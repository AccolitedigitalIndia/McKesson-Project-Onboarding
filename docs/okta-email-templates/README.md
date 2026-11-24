# Okta email templates

Author: Mehzabeen Malik

Okta sends these emails, not the app. An Okta administrator installs them in the
**customer org** under _Customizations → Emails_. Copy is from the wireframes (2.1,
3.15, 2.12). Nothing here has been applied to any tenant.

| File                   | Okta template                                  | Wireframe                 | Link target                                            |
| ---------------------- | ---------------------------------------------- | ------------------------- | ------------------------------------------------------ |
| `user-activation.html` | User Activation                                | 2.1 Invitation Email      | `<customer app>/activate?token=${activationToken}`     |
| `forgot-password.html` | Forgot Password                                | 3.15 Password Reset Email | `<customer app>/reset-password?token=${recoveryToken}` |
| `mfa-setup.html`       | Email Factor Enrollment (or a custom template) | 2.12 MFA Setup Email      | `<customer app>/login`                                 |

Notes:

- `${...}` are Okta template variables. Check them against the template editor's
  variable list for the org's Okta version (TBC). Replace `{{CUSTOMER_APP_URL}}` with
  each environment's customer app origin (TBC).
- The links must point to the app's own screens (above), not to Okta-hosted pages,
  because the custom screens handle activation and recovery.
- The invitation link is valid for 72 hours (confirmed by the client; replaces the
  wireframe's 7 days). Set the Okta activation token lifetime to 72 hours to match
  (Okta's default is 7 days).
- Sender address and display name (wireframe: `McKesson OnBoard
<no-reply@mckesson-onboard.com>`) need a verified custom email domain in Okta (TBC).
- The footer address is copied from the wireframes. Confirm it with McKesson.
