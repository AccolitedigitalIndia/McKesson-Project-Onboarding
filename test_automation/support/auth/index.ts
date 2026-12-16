import type { Page } from "@playwright/test";
import type { RealCustomer } from "../customer";
import { signInAsCustomer, signInReal } from "./customer";
import { signInAsStaff } from "./staff";

// Every way the suite signs in, in one place. A test says WHO it needs; the module does the steps.
//
//   await signInAs(page, { customer: customer.linked.email });   // mock sign-in (local)
//   await signInAs(page, { realCustomer });                      // real Okta (deployed), code from the inbox
//   await signInAs(page, { staff: staff.admin.email });          // staff mock sign-in (local)
//
// The steps for each are in customer.ts and staff.ts; the screens in pages/login-page.ts. When the
// identity provider changes, or a temporary bypass is added, the change is made here and only here.
// Session helpers (sessionStatus, signOut) are in session.ts.

export type SignInAs = { customer: string } | { realCustomer: RealCustomer } | { staff: string };

export async function signInAs(page: Page, who: SignInAs): Promise<void> {
  if ("customer" in who) return signInAsCustomer(page, who.customer);
  if ("realCustomer" in who) return signInReal(page, who.realCustomer);
  return signInAsStaff(page, who.staff);
}

export { sessionStatus, signOut } from "./session";
export { signInAsCustomer, signInReal, toCodeScreen } from "./customer";
export { signInAsStaff, startStaffSignIn, stubStaffApp } from "./staff";
