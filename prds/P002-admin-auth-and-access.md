# P002 — Admin authentication and access

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by Omar (backend), using the owner's answers.

## Decision

You have to be signed in as an active admin to see or do anything, and nobody can sign themselves up.

## Business rules

1. If you're not signed in, every page takes you to the sign-in screen.
2. Admins sign in with their email and password. Capital letters in the email don't matter.
3. Any failed sign-in shows the same message, "Invalid email or password", so nobody can guess which emails exist. It also takes the same time, so the wait gives nothing away either (T004).
4. A deactivated admin can't sign in, and if they're already signed in, they're sent out the next time they load or save anything.
5. Signing out works from any page and ends access straight away. Pressing Back afterwards shows nothing.
6. A session survives a page reload, and ends after 2 hours without activity, or 12 hours after signing in, whichever comes first. The 12-hour limit is a security limit set in T004, so that a session can't be kept alive for ever. When a session ends, you're asked to sign in again, with a note that your session expired.
7. Every logged action and every cancelled shipment shows which admin did it, by full name.
8. After 5 wrong passwords in a row for one email, signing in with that email is locked for 15 minutes. A locked sign-in shows the same "Invalid email or password", so the lock doesn't reveal whether the email exists. A successful sign-in resets the count.
9. There's no screen for managing admins, no Sign up and no "Forgot password" in this release. Admins are created and deactivated during setup, with a backend command (T008).
10. Every admin has a full name, and it's required.
11. A password has at least 10 characters, with at least one letter and one number.

## Acceptance criteria

- [ ] When you're signed out and open any page, you land on the sign-in screen, and there's no Sign up or "Forgot password".
- [ ] A wrong email, a wrong password and a deactivated account all show the same message.
- [ ] After 5 wrong passwords in a row, even the right password is refused for 15 minutes, with the same message.
- [ ] When an admin is deactivated while signed in, their next click that loads or saves anything takes them back to sign-in.
- [ ] After you sign out and press Back, no data shows.
- [ ] After you reload the page, you're still signed in.
- [ ] After 2 hours without activity, your next click takes you to sign-in with a note that your session expired.

## Open questions

None currently.
