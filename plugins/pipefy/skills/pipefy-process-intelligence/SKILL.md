---
name: pipefy-process-intelligence
description: >
  Use this skill when the user wants to analyze an existing pipe for
  improvement opportunities — automation gaps, manual bottlenecks,
  missing AI agents, field conditions, or adjacent processes. Acts as
  a process analyst: investigates, diagnoses, and improves the pipe
  in progressive rounds — each round delivers visible results.
tags: [pipefy, process-intelligence, optimization, automation, analysis]
---

# Process Intelligence

Read the [MCP reference](references/mcp.md) or [CLI reference](references/cli.md) for the surface you are using. Load only the relevant reference.

Analyze existing pipes for improvement opportunities and implement them progressively. **Investigate immediately. Diagnose with data. Improve progressively.**

---

## When to use

The user asks to analyze or improve an existing process:
- "Analyze my pipe"
- "How can I improve this process?"
- "Is this pipe optimized?"
- "Where are the bottlenecks?"

**Not for:** designing a new process from scratch → use `pipefy-process-design`. Justifying a change with numbers, without implementing it → use `pipefy-process-impact`.

---

## Prerequisites

- Pipe ID or name is known (or searchable via `search_pipes`).
- Read access to the pipe's cards and phase data.

---

## Steps — investigation (Round 1)

1. **Get pipe structure:**

   Operation: `get_pipe pipe_id=<id>`

   Capture: phases, field count per phase, automation count.

2. **Sample recent cards** (last 30–50):

   Operation: `get_records pipe_id=<id> first=50 include_fields=true order_by=[{"attribute": "CREATED_AT", "direction": "DESC"}]`

   Keep the sort: without it the oldest cards come first, and the first page is no sample of recent work. Look for: cards piling up in early phases, phases with 0 cards, fields left empty. `get_records` selects `createdAt`, `updatedAt` and `finishedAt` but no phase timestamps; the timed card read under the diagnosis framework does.

3. **Check automations:**

   Operation: `get_automations pipe_id=<id>`

   Look for: phases with no automations (manual handoffs), repeated manual steps.

4. **Check AI configuration:**

   Operation: `get_ai_agents repo_uuid=<PIPE_UUID>`

   For each active agent (`disabledAt` is null), read its behaviors to see which phases it already acts on:

   Operation: `get_ai_agent` with the agent's UUID

   Look for: no AI agents despite manual categorization or triage patterns, and hops an active behavior already covers (do not report those as manual).

---

## Diagnosis framework

Time-based signals need phase dates that `get_pipe` and `get_records` do not return. Per-card signals (stuck in a phase for more than 7 days, no update in weeks) come from a timed card read: one `execute_graphql` query on the pipe's cards, with `variables` `{"pipeId": "<id>"}`:

```graphql
query TimedCards($pipeId: ID!, $first: Int = 25, $after: String) {
  cards(pipe_id: $pipeId, first: $first, after: $after) {
    pageInfo { hasNextPage endCursor }
    edges { node {
      id done createdAt finished_at started_current_phase_at current_phase_age updated_at
      current_phase { name }
      phases_history { phase { name } firstTimeIn lastTimeOut duration }
    } }
  }
}
```

`duration` is seconds per phase; `lastTimeOut` is null on the phase the card is in. The `cards` query returns the oldest cards first and takes no sort, so the first pages describe the pipe's oldest cards, not recent work: page to the end, or use a pipe report export for recent numbers. It is a read with no confirmation, 25 cards per page (up to 50), so say how many cards the numbers come from. Pass `"after": <pageInfo.endCursor>` in `variables` for the next page.

Whole-pipe signals (a phase with no card in 90 days, cards leaving a phase per week) need every card, because the `cards` query returns the oldest cards first and takes no date filter or sort, so one page proves nothing about the cards it left out. Page the timed read until `hasNextPage` is false, or use a pipe report export (`pipefy-reports`) with `start_at_phase_<n>` and `end_at_phase_<n>` (`<n>` is a report index, not the phase id); the export needs an existing report (`get_pipe_reports`), and creating one with `create_pipe_report` is a write, so ask first. Without full coverage, say the signal was not checked; do not call a phase dead from a sample, and do not infer time from `cards_count`.

| Signal | Opportunity |
|--------|-------------|
| Cards stuck in a phase for >7 days | Add due date field + overdue automation |
| Phase transitions always done by same person | Automate the transition condition |
| Fields never filled in certain phases | Remove or make optional |
| Same comment posted repeatedly | A native rule only when a field test and an available comment action cover the step (`get_automation_actions`). When judgment decides the comment and an agent action covers it, recommend an AI agent on a card event. Otherwise, report the limitation or keep the comment manual. Offer a field update only if it carries the same signal and the user accepts that change. |
| No automation between intake and first action | Add "notify assignee" automation on card creation |
| Large field count on start form | Move optional fields to later phases |
| Phases with 0 cards over 90 days (whole pipe, not a sample) | Merge into a neighboring phase, or replace the hop with an automation or AI agent. Do not treat an empty phase as a reason to delete the pipe. |

Choose the Pipefy part for each opportunity with the selection table and the rules under it in `pipefy-process-design` ("Choose the Pipefy part for each step"). Repetition alone does not prove a need for AI: a native rule covers a repeated step with a fixed test. An AI agent can act on a card event, such as a new card or a move to a phase, not only in a conversation. When the table points at an AI automation or an AI agent, recommend it. Give the reason, the test, and the effect of a wrong output. A confirmed AI line in the specification is the user's yes. Without that yes or a request for AI, ask before creation. Do not ask again after a yes. "No AI" removes AI from the recommendations and the build, even after an earlier yes.

---

## Steps — improvement (Round 2+)

Each round focuses on 1–2 improvements; report results before proceeding.

**Example: automate a repeated manual step**

1. Identify the manual step and its trigger.
2. Call `get_automation_events` and `get_automation_actions` for the pipe; select a supported event and action.
3. Create the automation in the state from "Start state" in `pipefy-automations`. When the pipe has cards that the rule can match, create the automation inactive, then activate it in step 4 unless another off case applies. This example shows that inactive case:

   Operation: `create_automation pipe_id=<id> name="Automate manual step" trigger_id=<EVENT_ID> action_id=<ACTION_ID> active=false`

4. Read the rule and compare it with the request. If it matches and no other off case applies, activate it in this build without another question. Report the actual event and action. If either is unavailable, report the limitation instead of an invented ID.

**Example: add a field condition**

1. Identify a field that should only show when another field has a specific value.
2. Before you create a rule, read the current rules:

   - Read the rules of the requested phase with `get_field_conditions(phase_id)`.
   - If `startFormPhaseId` from `get_pipe` is not `phase_id`, also read `get_field_conditions(startFormPhaseId)`. Pipefy can store the rules of a phase on the start form.

   Before you compare, change each field reference in the planned rule and in the rules that you read to the field's `internal_id`. A reference can be the slug `id`, the `uuid`, or the `internal_id`. Find the `internal_id` with `get_phase_fields` or `get_start_form_fields`. Also read the action `hidden` as `hide`.

   A rule is equivalent when both rules have one expression and the expression and the actions are the same. If either list has an equivalent rule, tell the user that the rule exists. Then skip steps 3 and 4.

   The read does not show how two or more expressions combine (AND or OR). If a rule with two or more expressions has the same expressions and actions as the planned rule, show that rule to the user. Ask whether to create the new rule. Also make sure that the new rule does not contradict a rule in either list.
3. Read the field-condition input schema. Then create the condition. The API requires a `name`, so send it with the `condition` dict and the `actions` list. Use the field `internal_id` in `field_address` and in `phaseFieldId`. Pipefy saves a field slug in `field_address` without an error. Then a move fails for each card of the pipe that has an empty required field in its phase:

   Operation: `create_field_condition` with `<PHASE_ID>`, `name="Show follow-up"`, `<CONDITION_DICT>`, and `<ACTION_DICTS>`

   Each surface puts these values in a different place:

   - The SDK takes one `input` argument. It is a `CreateFieldConditionInput` with the keys `phaseId`, `name`, `condition`, and `actions`.
   - The MCP call is in the [MCP reference](references/mcp.md).
   - The CLI command is in the [CLI reference](references/cli.md).

4. Read the new rule back with `get_field_condition` and its id. Pipefy can store a field condition on the pipe's start form instead of the requested phase. The `get_pipe` result names the start form phase. A rule on the requested phase or on that start form is not an error. Do not delete it or create it again. If the read finds no rule, report the failure to the user.

---

## Output format per round

```
## Analysis — [Pipe Name]

### Findings
- [Finding 1]: [evidence from tool calls]
- [Finding 2]: ...

### Implemented this round
- [Change 1]: [tool called + result]

### Impact
[One line: minimum step done or proposed, time it returns to the team (formula with the missing numbers named), and the extra lift of the next step, or "next step does not close". Lead time only if this round already has dates.]

### Next round (if approved)
- [Opportunity]: [proposed action]
```

Keep Impact to one line. Do not invent volume, hourly cost, or lead time; name every missing number and ask for all of them in one question. For a fuller justification, read `pipefy-process-impact`. Do not recommend deleting a pipe.

---

## Success criteria

- Each round produces a concrete visible change (new automation, field condition, phase cleanup).
- The affected phase moves more cards: compare cards leaving it per week (`lastTimeOut` in the timed card read, or `end_at_phase_<n>` in a pipe report export) before and after the change, or ask the user.
- No improvement causes a regression (verify with `get_pipe` and `get_records` after each round).

## Failure modes

- **`get_records` returns no cards:** the pipe may have no cards yet. Analyze structure only, and recommend standing up intake (start form, portal, or an automation that creates cards) rather than removing the pipe.
- **`create_automation` fails with unknown event:** use `get_automation_events` to list valid triggers.
- **User pushes back on automation:** explain what the automation does in plain language before creating.

## See also

- `pipefy-automations` — detailed automation creation guide.
- `pipefy-ai-agents`: AI agents that act on a card event or in a conversation.
- `pipefy-observability` — check credit and execution data to quantify improvement impact.
- `pipefy-process-impact` for a fuller justification; this skill only emits the Impact line per round.
- `pipefy-process-score`: score the pipe from 0 to 100 before and after the changes.
