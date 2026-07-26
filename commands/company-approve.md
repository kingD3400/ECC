---
description: Approve a proposed agent-company plan at the human gate, promoting its work items from proposed to ready and notifying each assigned role. The only way work is released.
---

# /company-approve

The human gate. A plan proposed by the Chief stays blocked until this runs.

## Usage

```
/company-approve <plan-id>
```

Example:

```
/company-approve plan-20260726-075915-fd00
```

## What It Does

Invoke the `agent-company` skill with `$ARGUMENTS` as the plan id. It will:

1. Load every `proposed` work item for that plan.
2. Promote them to `ready`, clearing the `awaiting-gate` blocker.
3. Send each assigned role a handoff saying the work is released.

Underlying command:

```bash
python -m company approve "$ARGUMENTS"
```

To close a plan instead of releasing it:

```bash
python -m company reject "$ARGUMENTS" --reason "<why>"
```

## Before Approving

Read the plan task-by-task first:

```bash
python -m company board --plan "$ARGUMENTS"
```

Approving unread makes the gate meaningless. Check three things:

- **Scope** — does the task list actually deliver the goal, and nothing more?
- **Routing** — is each task with the role that should own it?
- **Capacity** — did anything land on a role that is already saturated?

If any answer is no, reject or send it back to the Chief with the specific
change rather than approving and correcting later.

If `$ARGUMENTS` is empty, list proposed plans and ask which to approve.
