---
name: aih-improve-harness
description: Assess recurring failures and readiness for a human-led harness review without writing changes.
---

# Improve Harness

## Trigger

Explicit `/aih-improve-harness`.

## Current behavior

Read the current private knowledge index and inspect relevant experience notes. Count distinct substantive experience records supported by an actual outcome or explicitly attributed user report; exclude duplicates, hypothetical/template entries and notes without outcomes. Report coverage limitations, the count, and recurring gaps only if supported.

Aim to collect 10–20 useful experience records before designing the improvement process. Ten is a starting threshold, not proof of readiness. If the corpus is incomplete or inaccessible, report uncertainty rather than a verified count. Even above the threshold, report readiness for a human-led design review; implementation requires a separate explicit decision.

## Review recurring failures

If the user provides an approved local failure export, use the offline
`evals/trajectory/bench.py failures` report when available. Check that the
evidence is relevant and independently supported. Group related observations,
count unique sessions, and identify counterexamples and missing coverage.
Do not double-count an exported observation already present in a note.

For a supported recurring issue in a sufficiently broad corpus, outline one
human-reviewed experiment. Give the hypothesis, relevant evidence IDs, a
held-out case, comparison conditions, expected benefit, possible regression
and rollback criterion. Above-threshold counts alone do not justify a change.
If the evidence is insufficient, explain what is missing and stop.

## Validation gate

Read-only at every experience count. Do not propose or apply automatic policy/Skill changes, create branches or commits, run autonomous optimization loops, or claim improvement without measured results.
