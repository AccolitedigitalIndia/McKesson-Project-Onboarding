import { PASSWORD_RULES, type PasswordRuleId } from "@lasso/api-types";
import { CREATE_PASSWORD_SCREEN, PASSWORD_RULE_LABELS } from "../../content/signinCopy";

// 2.8 / 3.8 "Password must include": ticks off as the user types. The
// identity provider still enforces the real policy on submit.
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
    <div id={id} className="flex flex-col gap-1.5">
      <p className="text-slate text-xs leading-4">{CREATE_PASSWORD_SCREEN.rulesTitle}</p>
      <ul className="flex flex-col gap-1">
        {PASSWORD_RULES.map((rule) => {
          const met = rule.test(password) && !serverFailed.includes(rule.id);
          return (
            <li key={rule.id} className="flex items-center gap-2 text-sm">
              <span
                aria-hidden="true"
                className={[
                  "flex size-4 items-center justify-center rounded-full text-[10px] font-bold",
                  met ? "bg-success text-white" : "border-border border bg-white",
                ].join(" ")}
              >
                {met ? "✓" : ""}
              </span>
              <span className={met ? "text-slate" : "text-slate-80"}>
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
