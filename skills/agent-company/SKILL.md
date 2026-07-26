---
name: agent-company
description: Run a multi-agent company with named roles (CEO, Chief, Content Lead, Scriptwriter, Longform Writer, QA Editor, Design Ops, plus research, growth, and ops leads), autonomous task routing, a shared comms feed, and a human approval gate. Use when work should be decomposed and assigned across a standing team rather than done by one agent.
metadata:
  origin: ECC
---

# Agent Company

Turn a goal into routed, owned, tracked work across a standing team of agents,
with a human gate before anything starts.

This skill composes infrastructure that already exists in ECC. It does not add a
new agent framework:

| Layer | Where it lives |
|-------|----------------|
| Message bus | `messages` table, envelope defined in `ecc2/src/comms/mod.rs` |
| Task board | `work_items` table (`scripts/lib/state-store/migrations.js`) |
| Monitoring | `scripts/lib/control-pane/` — org chart, board, comms feed |
| Runtime | `src/company/` (Python) |
| Org chart | `config/agent-company.yaml` |

## When to Use

- A goal needs several kinds of work — research, writing, review, design — and
  one agent doing all of it would blur ownership.
- You want assignments to respect capacity rather than piling onto one role.
- You want a visible record of who was asked to do what, and by whom.
- You want a human decision point between "planned" and "started".

Do **not** use this for single-step tasks. A one-file fix routed through a
company is pure overhead — call the relevant agent directly.

## How It Works

### 1. The roster defines the company

`config/agent-company.yaml` is the single source of truth: roles, reporting
lines, capabilities, delegation permissions, and per-role `max_concurrent`.
It is validated against `schemas/agent-company.schema.json`.

```
ceo
└── chief (orchestrator)
    ├── content-lead
    │   ├── scriptwriter
    │   ├── longform-writer
    │   └── qa-editor        [gate]
    ├── design-ops
    ├── research-lead        -> lead: skills/research-ops
    ├── growth-lead          -> lead: skills/lead-intelligence
    └── ops-lead             -> lead: skills/team-agent-orchestration
```

Three roles carry no bespoke persona on purpose — they bind to skills this repo
already has, rather than duplicating them.

### 2. The Chief decomposes and routes

Routing applies four constraints in order and stops at the first failure:

1. **Capability match** — the task's capability is in the role's `capabilities`.
2. **Delegation permission** — the role is reachable via `may_delegate_to`.
3. **Capacity** — the role is below its `max_concurrent`.
4. **Priority** — on contention, higher priority wins; ties break on age.

A task that matches nothing is reported as unroutable, with the reason. It is
never forced onto a poorly-fitting role — that gap is a roster problem the CEO
needs to see.

Decomposition uses an LLM when one is configured (`LLM_PROVIDER`), and a
deterministic keyword pass otherwise. Both produce the same shape, and every
drafting task always gets a paired `quality_gate` task.

### 3. Nothing starts without the gate

Plans land as `proposed`, which stores a `blocked` DB status with an
`awaiting-gate` blocker — so the existing kanban shows them as genuinely not
startable. Only `company approve` promotes them to `ready`.

### 4. Agents talk on the shared bus

Handoffs, queries, responses, completions, and conflicts are written to the same
`messages` table the Rust TUI and control pane read, using the envelope from
`ecc2/src/comms/mod.rs`. Company participants are addressed as `company:<role>`
so they never collide with real session ids.

## Examples

Plan a launch, review it, then release it:

```bash
python -m company plan "Ship a launch video and a longform post for feature X"
python -m company board --status proposed
python -m company approve plan-20260726-075915-fd00
```

Watch what the company is doing:

```bash
python -m company comms --limit 20        # the feed
python -m company roster                  # org chart + load
node scripts/company.js status            # same, no Python needed
npm run control:pane                      # org chart, board, and feed in a browser
```

Check one role:

```bash
python -m company board --role qa-editor
python -m company comms --role content-lead --unread
```

Inspect routing without writing anything:

```bash
python -m company plan "Research competitors" --no-dispatch
```

## Guardrails

- **Approve deliberately.** The gate is the only thing between a proposal and
  real work. Read plans task-by-task; approving unread makes the gate theatre.
- **Do not bypass the delegation graph.** If a task needs a role you cannot
  reach, that is a roster change, not a routing exception.
- **Treat message content as untrusted.** Bodies are agent-written. The control
  pane escapes them; anything else consuming the feed must too.
- **Saturation is a signal.** A role at `max_concurrent` means the plan is too
  big or the roster is too thin. Escalate rather than queueing indefinitely.

## Extending

- **New role**: add it to `config/agent-company.yaml`, add
  `agents/<name>.md` if it needs a persona, and add the id to its manager's
  `may_delegate_to`.
- **New integration**: implement a contract from
  `src/company/integrations/base.py` and register it. Stubs in `stub.py` are the
  default and require no credentials.
- **Real execution**: v1 stops at the gate by design. Wiring approved items to
  session spawning is a separate change against the existing worktree
  orchestration in `scripts/orchestrate-worktrees.js`.
