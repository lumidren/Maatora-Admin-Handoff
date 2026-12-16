# Skills

Three agent skills, one `SKILL.md` each. They are the team's method in files, so every agent works the same way:

| Skill | Use it when | It does |
| --- | --- | --- |
| [`/plan-task`](plan-task/SKILL.md) | New work has no task file yet | Reads the specs, asks instead of assuming, writes one task file |
| [`/groom-task`](groom-task/SKILL.md) | A task is old, or things changed | Flags every drift, asks, rewrites the task, updates PRDs and TDRs |
| [`/implement-task`](implement-task/SKILL.md) | A task is Ready | Builds it bottom-up, runs the checks, marks it Done |

**Where they live:** this folder is the shared copy. Claude Code reads them from [`.claude/skills/`](../.claude/skills/) in this repo, so they work in any Claude Code session opened in this folder. Edit the copy here, then copy it to `.claude/skills/` so both stay the same.

**Moving a task from `To Do` to `Ready`:** once all linked specs are marked `Accepted` by a person and every task in `Depends on:` is `Done`, run `/groom-task T###` (or flip the task status to `Ready` in the task file and `engineering/tasks/README.md`) before starting `/implement-task T###`.
