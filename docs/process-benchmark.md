# Process benchmark

[pipefy/process-benchmark](https://github.com/pipefy/process-benchmark) scores a Pipefy process from 0 to 100. A fixed program calculates the score, with no AI model, no network and no clock, so the same input always gets the same score. It is a separate tool: the packages in this repository do not depend on it.

It gives two scores:

- **Quality** tells how sound the design of a pipe is. It works on any pipe.
- **Benchmark** tells how well a pipe does what a fixed request asked for. Use it to compare processes that different people, tools or models built from the same request.

The [rubric](https://github.com/pipefy/process-benchmark/blob/v0.1.0/RUBRIC.md) lists every check, its points and its reason. It is the only source for them. The points are a draft: no group of people who build processes has checked them yet. The [README](https://github.com/pipefy/process-benchmark/blob/v0.1.0/README.md) has the commands and the file formats.

## How Quality works

A pipe starts at 100 and loses points for defects in five areas:

| Area | Points | Question |
|------|--------|----------|
| Flow | 25 | Can every card move through the phases and finish? |
| Automations | 20 | Are the rules turned on, do they point at real fields and phases, and do they fire when they should? |
| Data | 20 | Does the process ask for data and require some of it, with valid options and clear labels? |
| Ownership | 25 | Does each phase have a time limit, instructions and a next step? |
| Clarity | 10 | Can people tell phases and rules apart, and see which choice moves the card? |

Additions earn nothing. One more phase, automation or AI agent only helps when it fixes a defect.

Some defects are critical, such as a pipe with no final phase, a rule that uses a deleted field, or a credential in a description. A critical defect limits Quality to 49.

## How Benchmark works

```text
Benchmark = 70% acceptance + 30% Quality
```

Acceptance is the share of points of the tests that pass. The tests come from the request. Some follow one card through the process, and others read one fact, such as a time limit. A failed critical test limits Benchmark to 59.

## Example

The request asks for a purchase process with an approval by amount. In this pipe, one phase has no time limit, and the automation that returns a rejected purchase starts only when the decision changes. A person who picks "Rejected" first and writes the reason later leaves the card stuck.

```text
Status: complete
Benchmark: 92.3 / 100
  Acceptance: 91.0 / 100
Quality: 95.3 / 100
  FAIL  Rejection, then reason: the card returns to Request: the card is in "Approval"
  automations: 18.0 / 20
    -2.0  rules.survives_fill_order
      automation "Rejected with a reason returns to Request": the card stays stuck when "Rejection reason" is filled last. Add every field that the move needs to the trigger.
  ownership: 22.3 / 25
    -2.7  ownership.time_limits
      phase "Purchase": it has no time limit. Set the time that a card may stay in the phase.
```

Quality is 100 − 2.0 − 2.7 = 95.3. Benchmark is 0.7 × 91.0 + 0.3 × 95.3 = 92.3. The areas without a defect are left out of this example.

## What the score does not say

- It describes the design of the process, not how the team uses it. It reads no cards, volumes or delays.
- It cannot tell if a description is true or if the process suits the business.
- It is generous with weak processes. Use it to compare processes and to find defects, not as a pass mark.
- When a part of the pipe cannot be read, the result is a range and not a number.
- One run per tool or model proves nothing, because their output changes from run to run. Repeat the runs and use the `compare` command, which says "no demonstrated difference" when the data does not show one.
