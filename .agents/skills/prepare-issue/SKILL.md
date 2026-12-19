---
name: prepare-issue
description: Turn a clear request or resolved decision map into a delivery-ready issue with observable acceptance criteria. Use when preparing or refining implementation work for another engineer.
---

# Prepare an issue

Read the request, the relevant code or product documentation, the project's tracker conventions, and any decisions already made.
Find existing issues covering the same outcome and build on them.
If a product choice changes the expected behavior, ask the person who owns it.
If available, use `grill-me` from Matt Pocock for an open-ended interview or `wayfinder` when dependent decisions span sessions.

Write a ticket another engineer can pick up with the repository alone:

- Name the consumer, their entry point, the behavior they need, and relevant scope limits.
- Give a concrete input or starting state, the action, and the expected observation.
- Identify how to demonstrate acceptance and which public interface is agreed for tests.
- Name any properties that must remain preserved alongside the new behavior.
- For a claim about aggregate AI quality, agree on the evaluation cases, metric and threshold; for a single behavior, a representative conversation and its tool trace may suffice.
- Link actual dependencies and existing decisions. Split independently useful outcomes when they need separate delivery.

## Map journeys when preparing from a parent spec

A parent spec is optional: an already-complete standalone issue remains directly usable without one.
When preparing tickets from a parent spec, build a journey and preservation map:

- Extract a stable unique `key` per criterion, along with `consumer`, `input`, `initial_state`, `action`, `expected`, `preserved_properties`, and `test_interface`.
- Link the `tickets` covering each criterion and record `journey_demo` naming where the full integrated journey is demonstrated.
- Treat any criterion without a linked ticket as an explicit gap even when all remaining tickets are approved or closed.
- When a product decision is ambiguous (for example, an unspecified threshold or behavior), emit a question stating the `decision`, `consequence`, `risk`, and `maintenance` impact; never invent thresholds.
- Check existing keys and tickets before adding entries on retry so reruns do not create duplicates.

To verify a journey map reproducibly against a spec or standalone issue, run:

```sh
python3 .agents/skills/prepare-issue/scripts/check_journey_map.py <journey-map.json>
```

The checker validates required fields, rejects duplicate keys or duplicate ticket links, keeps standalone maps usable without a spec, surfaces trade-off questions, and exits non-zero on coverage gaps even when remaining tickets are listed in `approved_tickets`.

If the existing issue already meets these conditions, return it with its title and the agreed check.
Publish or update the identified issue when the request authorizes tracker writes; otherwise return the ready-to-paste body.
On retry, look up the existing issue before creating another.
The handoff to deliver-issue is the issue reference or its complete agreed body.
