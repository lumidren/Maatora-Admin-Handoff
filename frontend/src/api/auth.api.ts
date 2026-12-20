// Sign-in, who is signed in, and Sign out (tasks/T003, P002).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Admin, LoginInput } from "./types";

export const meKey = ["auth", "me"] as const;

export function useMe() {
  return useQuery({
    queryKey: meKey,
    queryFn: () => api<Admin>("/auth/me"),
    retry: false,
    staleTime: Infinity,
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: LoginInput) => api<Admin>("/auth/login", { method: "POST", json: input }),
    onSuccess: (admin) => {
      qc.clear();
      qc.setQueryData(meKey, admin);
    },
  });
}

/** P002 rule 5: Sign out ends access at once and leaves no data in the cache. */
export function useSignOut() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<null>("/auth/logout", { method: "POST" }),
    onSettled: () => qc.clear(),
  });
}
