import { PASSWORD_RULES, type PasswordRuleId } from "@mckesson/api-types";
import { RequirementList } from "@mckesson/ui";
import { CREATE_PASSWORD_SCREEN, PASSWORD_RULE_LABELS } from "../../content/signinCopy";

// 2.8 / 3.8 "Password must include" (Figma 2526:3253), checked as the user
// types: each rule shows a check once the password meets it, and goes back to
// a bullet when it no longer does. Screen readers hear "met" or "not met" after
// each rule. A rule the identity provider rejected on submit stays unmet until
// the password changes. The identity provider still enforces the real policy.
export function PasswordRules({
  password,
  serverFailed = [],
  id,
}: {
  password: string;
  serverFailed?: string[];
  id: string;
}) {
  return (
    <RequirementList
      id={id}
      title={CREATE_PASSWORD_SCREEN.rulesTitle}
      metLabel={CREATE_PASSWORD_SCREEN.met}
      notMetLabel={CREATE_PASSWORD_SCREEN.notMet}
      items={PASSWORD_RULES.map((rule) => ({
        id: rule.id,
        label: PASSWORD_RULE_LABELS[rule.id as PasswordRuleId],
        met: rule.test(password) && !serverFailed.includes(rule.id),
      }))}
    />
  );
}

export function meetsAllRules(password: string): boolean {
  return PASSWORD_RULES.every((rule) => rule.test(password));
}
