---
description: Decompose a company goal into tasks, route each to an agent role by capability and capacity, and write them to the board as a proposed plan. Proposes only — nothing starts until approved.
---

# /company-plan

Turn a goal into routed, owned work across the agent company. This **proposes**;
it never starts anything.

## Usage

```
/company-plan <goal>
```

Examples:

```
/company-plan Ship a launch video and a longform post for feature X
/company-plan Research the competitive landscape and write a comparison piece
```

## What It Does

Invoke the `agent-company` skill with `$ARGUMENTS` as the goal. The Chief will:

1. Decompose the goal into tasks, each with one owner, one deliverable, and one
   required capability. Every drafting task gets a paired quality-gate task.
2. Route each task by capability match, delegation permission, and available
   capacity, reporting any task it cannot route rather than forcing a bad fit.
3. Write the tasks to the shared `work_items` board as `proposed`, and send a
   `task_handoff` message to each assigned role.

Underlying command:

```bash
python -m company plan "$ARGUMENTS"
```

Add `--no-dispatch` to inspect the routing without writing to the board.

## After Planning

The plan sits at the gate. Review it, then release it:

```
/company-status
/company-approve <plan-id>
```

If `$ARGUMENTS` is empty, ask the user what the goal is. A goal needs an
outcome, an audience, a definition of done, and a constraint — if any is
missing, ask before planning.
