---
name: implement-task
description: Build one Ready Admin Dashboard task, bottom-up, and verify it. Use when someone asks to implement, build or code a task file from engineering/tasks/. Refuses tasks that are not Ready, follows the layered architecture, stops and asks on any surprise, and marks the task Done only when every check and acceptance criterion passes.
---

# /implement-task

Builds exactly one task. Usage: `/implement-task T001` means the **task** file `engineering/tasks/T001-*.md`, never the TDR `tdrs/T001`.

## Start gate

Do not write any code or modify the task file unless **all** of these are true. If one fails, stop immediately, say which one failed, and suggest `/plan-task` or `/groom-task` (or human spec acceptance).

- The task file exists in `engineering/tasks/`. If it does not, stop and suggest `/plan-task`.
- The task status is **Ready** (or **In Progress** when resuming a previously started task).
- Its **Open Questions** section is empty or every question has an answer, and it has no Blockers.
- Every task in **Depends on** exists and is **Done**.
- Every PRD and TDR it links to — plus `engineering/architecture.md`, `engineering/database.md`, and (for UI tasks) `engineering/design-system/` — is **Accepted** (set by a person, never by an agent).

## Hard rules

1. **Only this task.** No extra features, no refactors outside its How, no "while I'm here" changes. Respect the Phase 1 spec ownership in `README.md` (never edit the other teammate's specs); for Phase 2 build work, full-stack edits inside this task's `How` are permitted for the task owner (for `Owner: BOTH` tasks, confirm which side you are building or coordinate via `In Progress` handoff).
2. **Layered architecture** (`engineering/architecture.md`). Presentation calls actions only; actions enforce auth/session checks, validate input, and call services; services call repositories; only repositories talk to the database. Never skip a layer, never import upward. Name files by layer, as the architecture says.
3. **Bottom-up.** Build in this order: database → repository → validation schema → service → action → UI. Finish and check each layer before the next. For infrastructure or chore tasks where a layer is marked `N/A`, skip it cleanly; for initial scaffolding chores (such as `tasks/T001`), you may create project manifests (`pyproject.toml`, `package.json`) and config first so Layer 1 can be verified.
4. **Versions from the TDRs.** Use exactly the libraries and versions the TDRs name. Never add a dependency the TDRs do not list; if one seems needed, stop and ask.
5. **Surprise mid-way? Stop and ask.** If the code, schema or a spec does not match the task, or a rule is unclear, stop building and ask with the AskUserQuestion tool (choices, your recommendation first, "Other" always possible). If you cannot ask, write the question under Open Questions as `- YYYY-MM-DD · Question? (choices, recommendation) → waiting`, set the task `Blocked`, update `engineering/tasks/README.md`, and stop. Record every answer in the task under Open Questions, dated. If the answer changes a business rule or technical decision (PRD/TDR), set the task `Blocked` (updating `engineering/tasks/README.md`) and stop so the task goes back to `/groom-task` cleanly.
6. **Real checks.** Lint, typecheck and tests must pass. Never skip, silence or delete a failing check to make it pass. Always run backend tests against `maatora_test` — never `maatora_dev` (`tdrs/T008`).

## Steps

1. Verify the task file exists, then read `README.md`, `engineering/tasks/README.md`, the task file, every task in `Depends on:`, every PRD and TDR it links to, `engineering/architecture.md`, `engineering/database.md`, and (for UI work) `engineering/design-system/`.
2. Check the **Start gate** above. If any item fails, stop immediately without editing the task file.
3. Audit the current code for drift from the task (what exists, what differs). Any drift that needs a decision: rule 5.
4. Set the task status to **In Progress** and update its line in `engineering/tasks/README.md`.
5. Build the How steps bottom-up (rules 2 and 3). Add or update tests for each layer as you go.
6. Run the full quality gate from `tdrs/T008` (from `backend/`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app` — plus `seed` once `backend/seed/` has modules — `uv run pytest` on `maatora_test`; from `frontend/`: `npx tsc --noEmit`, `npx eslint .`, `npx prettier --check .`, `npx vitest run`, plus `npm run check:tokens` per `engineering/design-system/usage.md`). Fix what fails.
7. Go through every Acceptance Criterion against the real database, through the UI where the criterion says so (or via exact CLI/automated checks for non-UI chores). Because Playwright is intentionally excluded (`tdrs/T001`), a headless CLI agent proves backend/real-DB and Vitest checks itself, starts the local servers (or gives the user the exact click-through steps), and confirms manual browser verification with the user via `AskUserQuestion` before ticking UI click-through criteria. Note how each one was proven.
8. Only when all checks pass and every criterion is proven: tick the criteria in the task, set the status to **Done**, and update `engineering/tasks/README.md`.
9. Tell the user what was built, file by file and layer by layer, how each criterion was proven, and anything left for a later task.
