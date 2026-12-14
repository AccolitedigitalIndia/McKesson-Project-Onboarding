import { TextAnchor } from "@mckesson/ui";
import { EMAIL_SCREEN } from "../../content/signinCopy";
import { SIGNIN_LINKS } from "../../lib/signinLinks";

// The "Still need help?" block under the divider on 0.1 Log In (Figma 1:2059),
// also on the invitation's Log In screen.
export function SignInHelp() {
  return (
    <div className="text-mck-navy-80 type-body-m flex flex-col gap-[5px]">
      <p className="font-bold">{EMAIL_SCREEN.helpTitle}</p>
      <p>{EMAIL_SCREEN.helpCustomers}</p>
      <p>
        {EMAIL_SCREEN.helpStaffPrefix}
        <TextAnchor variant="inline" href={SIGNIN_LINKS.itSupport}>
          {EMAIL_SCREEN.itSupport}
        </TextAnchor>
      </p>
    </div>
  );
}
