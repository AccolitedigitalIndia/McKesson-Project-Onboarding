import { useMutation } from "@tanstack/react-query";
import {
  postPasswordLogin,
  postChoosePassword,
  postPasswordStatus,
} from "../../services/passwordLoginApi";

// The dev/QA-only password sign-in. Passwords and answers live only in the form's state: `reset()`
// after every attempt detaches them, and gcTime: 0 drops them from the mutation cache as soon as
// nothing observes the mutation (the default keeps them for minutes).
export function usePasswordLogin() {
  return useMutation({
    gcTime: 0,
    mutationFn: ({ email, password }: { email: string; password: string }) =>
      postPasswordLogin(email, password),
  });
}

export function usePasswordStatus() {
  return useMutation({
    gcTime: 0,
    mutationFn: ({ email }: { email: string }) => postPasswordStatus(email),
  });
}

export function useChoosePassword() {
  return useMutation({
    gcTime: 0,
    mutationFn: (input: Parameters<typeof postChoosePassword>[0]) => postChoosePassword(input),
  });
}
