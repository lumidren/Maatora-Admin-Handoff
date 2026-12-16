---
name: groom-task
description: Bring an existing Admin Dashboard task file back in line with the code and the specs. Use when a task was planned days ago, when tasks were built out of order, or when a business rule changed. Flags every drift, asks instead of assuming, rewrites the task and updates the affected PRDs and TDRs. Never writes app code.
---

# /groom-task

Makes an old task true again before anyone builds it. Usage: `/groom-task T007` means the **task** file `engineering/tasks/T007-*.md`, never the TDR `tdrs/T007`. If the task file does not exist, stop and suggest `/plan-task`. If the task status is **`Done`**, do **not** reopen or downgrade it — report any drift and suggest `/plan-task` for a follow-up task. If it is **`In Progress`**, warn the user about partial code before rewriting.

Statuses are the same as in `/plan-task`: PRDs `Assumed | Accepted`, TDRs and engineering docs (`architecture.md`, `database.md`, `design-system/`) `Draft | Accepted` (only a person sets `Accepted`), tasks `Blocked → To Do → Ready → In Progress → Done`.

## Hard rules

1. **Never build.** Grooming changes task, PRD, TDR, architecture, database, and design-system files only, never app code.
2. **Zero assumptions.** Every unclear point is asked with the AskUserQuestion tool: 2–4 choices, your recommendation first marked "(Recommended)" with a one-line reason, "Other" always possible. If you cannot ask at all, write each question under Open Questions as `- YYYY-MM-DD · Question? (choices, recommendation) → waiting`, set the task `Blocked`, update `engineering/tasks/README.md`, and stop.
3. **Flag every drift.** A drift is any difference between the task and the code, a PRD, a TDR, an engineering doc (`architecture.md`, `database.md`, `design-system/`), or another task (including missing `Specs:` or `Depends on:` links). List them all, even small ones.
4. **Business changes travel.** If the owner changed a business rule, update the PRD that owns it, date the change in that file (dropping an `Accepted` PRD back to `Assumed` for human re-acceptance), respect the spec ownership in `README.md` before editing the other teammate's specs, and re-groom or flag every other task that depends on that PRD (for already-`Done` tasks, flag and suggest `/plan-task` rather than downgrading).
5. **Technical changes travel.** If a technical choice changed, respect the spec ownership in `README.md` before editing the other teammate's specs, update the TDR and any affected `engineering/architecture.md`, `engineering/database.md`, or `engineering/design-system/` file, date the change, and drop any edited `Accepted` file back to `Draft` for human re-acceptance; a new decision gets a new TDR number.
6. **One problem per task.** If grooming shows the task now covers two problems, ask which half stays in this task ID, rewrite this task, check downstream tasks' `Depends on:`, and plan the second half with `/plan-task`.

## Steps

1. Read the task file. Read every PRD, TDR and task it links to, plus `prds/README.md`, `prds/OPEN-QUESTIONS.md`, `prds/OWNER-ANSWERS.md`, `prds/ANSWERED-QUESTIONS.md`, `tdrs/README.md`, `README.md`, `engineering/tasks/README.md`, `engineering/architecture.md`, `engineering/database.md`, and `engineering/design-system/` (for UI work) so newly added or unlinked specs are never missed.
2. Analyse the current code the task touches: what already exists, what changed since the task was planned, and what the task would affect.
3. Write a drift list across five groups: **code**, **PRDs**, **TDRs**, **engineering docs**, and **related tasks**. For each item: what the task says, what is true now.
4. Sync unambiguous, already-decided PRD/TDR rules directly (keeping them listed in your drift report). Ask (rule 2) about every drift that requires a decision: task splits, missing dependency or ownership boundaries, unconfirmed owner items, or changes to a PRD/TDR itself. Record each question and answer, dated, under the task's **Open Questions**.
5. Apply rules 4 and 5 to every answer.
6. Rewrite the task: update metadata headers (`Depends on:`, `Specs:`, `Owner:`) and add or update `Groomed: YYYY-MM-DD` (never duplicate it); rewrite What, Why, How (numbered, bottom-up, marking N/A layers for chores), Acceptance Criteria, Blockers, Open Questions.
7. Set the status with the same gate as `/plan-task` (never downgrading a `Done` task):
   - **Blocked** if any Open Question is unanswered or a Blocker remains
   - **Ready** only when Open Questions = 0, no Blockers, every dependency exists and is `Done`, and every linked PRD, TDR, `engineering/architecture.md`, `engineering/database.md` (and `engineering/design-system/` for UI tasks) is `Accepted`
   - **To Do** otherwise.
8. Update (or insert, if missing) its row in `engineering/tasks/README.md`, including any title change after a split.
9. Tell the user the drifts found, what changed in which files, and the new status.
