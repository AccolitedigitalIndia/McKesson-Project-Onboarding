---
name: activate-owner-qa
description: Activate the user's PIM-eligible Owner role on the QA resource group (rg-mckesson-onboarding-account-qa), 6 hours by default. Use when the user says "activate owner qa", "activate my QA owner role", or before a Terraform apply, role grant or Key Vault change in QA that gets AuthorizationFailed.
---

# Activate Owner on QA

Self-activates the user's eligible **Owner** role on `rg-mckesson-onboarding-account-qa` (subscription "Bounteous Main") with
Privileged Identity Management. Default duration **6 hours**; another number of hours may be given ("activate owner qa 8").
It uses the same script as `activate-owner-dev`.

## Steps

1. `az account show` must show the user's own account. If it is not signed in, or a call says the refresh token expired, ask the
   user to run `! az login` (the session cannot do it).
2. Run:

   ```bash
   bash .claude/skills/activate-owner-dev/activate_owner.sh qa [hours]
   ```

   It prints `Owner on <rg> for <n>h: Provisioned`.
3. Say the result in one sentence (resource group, hours, status). A role can take about a minute to take effect.

## Rules

- Only the QA resource group, only Owner, only for the signed-in user. Never activate another resource group or role without the
  user asking for it by name.
- "No eligible Owner role" means the user's PIM eligibility has ended: say so, do not look for another way in.
- The activation expires by itself; there is nothing to clean up. QA changes still go through Terraform and a PR.
