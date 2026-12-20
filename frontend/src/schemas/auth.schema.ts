// Sign-in form (tasks/T003): only a non-empty email and password. The 10-character password
// rule is never checked here, so every attempt reaches the API and counts toward lockout.
import { z } from "zod";

export const signInSchema = z.object({
  email: z.string().trim().min(1, "Enter your email.").pipe(z.email("Enter a valid email.")),
  password: z.string().min(1, "Enter your password."),
});
export type SignInForm = z.infer<typeof signInSchema>;
