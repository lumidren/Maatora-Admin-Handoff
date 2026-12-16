# P004 — Company profile and contract

## Status

**Accepted** (13 Dec 2026, lumidren and Omar). Written by lumidren (UI), using the owner's answers. 

## Decision

Admins fill in and edit each company's profile, its contracts and its subscriptions.

## Business rules

1. The profile keeps two dates, when the contract was signed and when it starts, plus one contact person with a name, phone, email and address. All of these are required.
2. A company can have several contracts over time, newest first. Each one has a number, the contractor, its dates and the signed PDF. The contractor is the customer's signatory, saved as a name on the contract. The PDF is required and can be up to 10 MB.
3. Each subscription covers one device installed in one of the company's trucks, and is billed every month. It starts on the day the device is installed and ends on the day it's removed or goes into Fault (P007), so the subscriptions always match the installed devices. Its price and how it's billed come with payments (rule 6); until then, subscriptions are shown but can't be edited.
4. A company is either Active or Inactive, and an admin sets it by hand (P003). The owner meant Active to mean "paying"; it will be worked out from payments once they're built (rule 6).
5. Subscription amounts are in Egyptian pounds (EGP).
6. Payments come later; the owner will decide how they work.

## Acceptance criteria

- [ ] When you save a profile with both dates and every contact field, then reload, it's all there. If the email is empty, it won't save.
- [ ] When you add two contracts, the newest shows first and its PDF opens. A missing PDF, a 12 MB PDF and a Word file are all refused.
- [ ] A company with three devices installed in its trucks shows three monthly subscriptions. When one device is removed, its subscription shows that day as its end.

## Open questions

None currently.
