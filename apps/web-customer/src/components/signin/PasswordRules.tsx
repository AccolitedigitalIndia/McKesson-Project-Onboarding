import { PASSWORD_RULES, type PasswordRuleId } from "@lasso/api-types";
import { CREATE_PASSWORD_SCREEN, PASSWORD_RULE_LABELS } from "../../content/signinCopy";

// 2.8 / 3.8 "Password must include" (Figma 1:1066): the rules as a bulleted
// list. Screen readers also hear whether each rule is met as the user types.
// The identity provider still enforces the real policy on submit.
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
    <div id={id} className="flex flex-col gap-2">
      <p className="text-content-brand type-body-m font-medium">
        {CREATE_PASSWORD_SCREEN.rulesTitle}
      </p>
      <ul className="flex flex-col gap-0.5">
        {PASSWORD_RULES.map((rule) => {
          const met = rule.test(password) && !serverFailed.includes(rule.id);
          return (
            <li key={rule.id} className="text-mck-navy-80 type-body-m flex items-center gap-1">
              <span aria-hidden="true" className="bg-mck-navy-100 size-1 shrink-0 rounded-full" />
              <span>
                {PASSWORD_RULE_LABELS[rule.id as PasswordRuleId]}
                <span className="sr-only">
                  {", "}
                  {met ? CREATE_PASSWORD_SCREEN.met : CREATE_PASSWORD_SCREEN.notMet}
                </span>
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function meetsAllRules(password: string): boolean {
  return PASSWORD_RULES.every((rule) => rule.test(password));
}
