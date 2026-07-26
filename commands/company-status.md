---
description: Show the agent company org chart with per-role load, the work-item board by status, the inter-agent comms feed, and recorded telemetry.
---

# /company-status

What the agent company is doing right now: who exists, what they are holding,
and what they have said to each other.

## Usage

```
/company-status [role]
```

Examples:

```
/company-status
/company-status qa-editor
```

## What It Does

Invoke the `agent-company` skill to report:

1. **Org chart** — roles, reporting lines, and each role's in-flight count
   against its `max_concurrent`, flagging saturated roles.
2. **Board** — company work items grouped by status (`proposed`, `ready`,
   `running`, `returned`, `done`, `rejected`).
3. **Comms** — recent handoffs, queries, responses, completions, and conflicts.
4. **Telemetry** — counts of routed, unroutable, approved, and rejected work.

Underlying commands:

```bash
python -m company roster
python -m company board
python -m company comms --limit 20
python -m company telemetry
```

Scoped to one role, when `$ARGUMENTS` names one:

```bash
python -m company board --role "$ARGUMENTS"
python -m company comms --role "$ARGUMENTS"
```

Without a Python environment, the same state reads from Node:

```bash
node scripts/company.js status
npm run company:status
```

For the live browser view — org chart, board, and comms feed together:

```bash
npm run control:pane
```

## Reading the Output

- **Proposed items** are waiting at the gate, not stalled. Release with
  `/company-approve`.
- **Saturated roles** mean the plan outran capacity. Escalate rather than
  queueing more.
- **Unroutable tasks** mean no reachable role has the capability — a roster gap,
  not a routing bug.
