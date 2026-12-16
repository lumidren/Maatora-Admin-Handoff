---
name: plan-task
description: Plan one new piece of work for the Admin Dashboard as a task file. Use when someone asks to plan, add or start a feature, fix or chore that has no task file yet. Reads the specs first, asks instead of assuming, and writes engineering/tasks/T###-name.md. Never writes app code.
---

# /plan-task

Turns a request into **one** task file that a fresh agent can build without guessing. You plan; you do not build.

## Names and statuses

- **Task** files live in `engineering/tasks/` and are numbered `T001`, `T002` … in order. **TDR** files live in `tdrs/` and also use `T###`. Always write the folder when you refer to one: `tasks/T004` or `tdrs/T004`.
- **PRD** status: `Assumed` (not yet confirmed by the owner) or `Accepted`. **TDR** and engineering doc (`engineering/architecture.md`, `engineering/database.md`, `engineering/design-system/`) status: `Draft` or `Accepted`. Only a person (lumidren, Omar, or the owner, after review) sets any spec to `Accepted`. You never do.
- **Task** status: `Blocked` (a question is open or a Blocker remains) → `To Do` → `Ready` → `In Progress` → `Done`.

## Hard rules

These are rules, not suggestions. Breaking one means the task is wrong.

1. **Specs and architecture first.** Before planning, read:
   - every PRD in `prds/` that the work touches, plus `prds/README.md`, `prds/OPEN-QUESTIONS.md`, `prds/OWNER-ANSWERS.md`, and `prds/ANSWERED-QUESTIONS.md`
   - every TDR in `tdrs/` that the work touches, plus `tdrs/README.md`
   - `engineering/architecture.md` and `engineering/database.md` (plus `engineering/design-system/` for any UI work)
   - `README.md` (who owns what) and `engineering/tasks/README.md`

   Then decide whether the database schema must change. If it must, the task says so in **How**.
2. **Missing specs block, they are not filled in.** If a PRD, TDR, `architecture.md`, `database.md`, or `engineering/design-system/` file the work needs is missing or still a stub, do not invent its content. You may plan the task, but list each missing spec under **Blockers**, keep the task `Blocked`, and tell the user which spec must be written first. If the user answers a business question during planning, you may create the missing PRD with status `Assumed` holding only the answered rules; never create a TDR's decision yourself, only a `Draft` with the options.
3. **Zero assumptions.** Never guess a business rule, a field, a schema detail, a limit or an error behaviour. If the files do not say it, ask.
4. **Ask with the question tool.** Use the AskUserQuestion tool. Each question offers 2–4 concrete choices, puts your recommended choice first marked "(Recommended)", and says why in one line. The user can always answer "Other". If you cannot ask at all (no tool, no chat), write each question with its choices and recommendation under **Open Questions**, write the `Blocked` task file and its `engineering/tasks/README.md` row, report per Step 12, and stop.
5. **One problem per task.** A task is one capability a person can see and demo on its own, built through every layer (database to UI), for example "add, edit and delete a company's trucks". Split it when it holds two capabilities that could be shown separately (trucks and drivers), or when it would take more than about one day. For infrastructure or chore tasks (such as scaffolding, seed scripts, or CLI commands), keep the scope to one coherent setup/tooling slice.
6. **What, Why, How, in that order.** How is a numbered list of steps, bottom-up: database → repository → validation schema → service → action → UI. For infrastructure or chore tasks where a layer does not apply, explicitly write `N/A — <reason>` rather than inventing unused layers.
7. **Duplicate guard.** If a task with a similar title or goal exists, stop and ask what is different before planning. Do not create a second task for the same problem.
8. **Record every decision.** Each question and its answer goes under **Open Questions** in the task, with the date. While any question is unanswered, the task status is `Blocked`.
9. **No stale specs.** If an answer changes or adds a business rule, update the PRD that owns it (dropping an `Accepted` PRD back to `Assumed` for human re-acceptance); if it changes a technical choice, update the TDR and any affected `architecture.md`, `database.md`, or `design-system/` file (dropping an `Accepted` file back to `Draft` for human re-acceptance). Add the date of the change in that file, and respect the spec ownership in `README.md` before editing the other teammate's specs. A task must never disagree with a PRD or TDR.
10. **Never write app code.** Planning only.

## Steps

1. Ask what the work is, in one sentence, if the request is not clear.
2. Read the files in rule 1. List the PRDs (`P###`) and TDRs (`tdrs/T###`) the work depends on, and note any that are missing or stubs (rule 2).
3. Check `engineering/tasks/README.md` for a similar task (rule 7).
4. List every unknown. Ask them, a few at a time (rule 4).
5. Apply rules 2 and 9 to every answer.
6. If the work must split (rule 5), plan the parts in order; a later part may depend on an earlier part planned in this same run.
7. Pick the number: one more than the highest task number in `engineering/tasks/`, or `T001` if there is none.
8. Pick the owner from `engineering/tasks/README.md` and the Owners table in `README.md`. If the work belongs to both, ask whether to split it into single-owner tasks or keep `Owner: BOTH`; ask if it is otherwise unclear.
9. Decide the status:
   - `Blocked` if any Open Question is unanswered or a Blocker remains
   - `To Do` if questions are closed and no Blockers remain, but a dependency is not `Done`, or any linked PRD, TDR, `engineering/architecture.md`, `engineering/database.md` (or `engineering/design-system/` for UI tasks) is not `Accepted`
   - `Ready` only if Open Questions = 0, no Blockers, every dependency exists and is `Done`, and every linked PRD, TDR, `engineering/architecture.md`, `engineering/database.md` (and `engineering/design-system/` for UI tasks) is `Accepted`
10. Write `engineering/tasks/T###-short-name.md` with that status, using the template below.
11. Add one line for it in `engineering/tasks/README.md`.
12. Tell the user the task number, its status, and exactly what is still needed for it to become `Ready`.

## Task template

```markdown
# T### · Title

Status: Blocked | To Do | Ready | In Progress | Done
Depends on: tasks/T###, tasks/T### (or none)
Specs: P###, P###, tdrs/T###
Owner: lumidren | Omar | BOTH
Planned: YYYY-MM-DD

## What
The problem or case, in plain words. One capability only.

## Why
Why now, and the specs it serves.

## How
1. Database: …
2. Repository: …
3. Validation schema: …
4. Service: …
5. Action / controller: …
6. UI: …

## Acceptance Criteria
- [ ] Each one can be proven by clicking through the UI against the real database (or via exact CLI / automated checks for non-UI infrastructure chores).

## Blockers
Missing specs or anything else that stops it from starting.

## Open Questions
- YYYY-MM-DD · Question? (choices, recommendation) → Answer, or "waiting"
(Empty = no open questions.)
```
