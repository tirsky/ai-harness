---
name: aih-reflect
description: Extract reusable, evidence-grounded lessons from completed professional tasks; preview by default and save only with explicit approval.
---

# Reflect

## Trigger

Explicit `/aih-reflect [task or experiment]` or a clear request to extract lessons from completed work. Use the relevant conversation and accessible artifacts. If no actual task or outcome is available, request the missing evidence rather than inventing an experience.

## Workflow

1. Identify the goal, observed actions, outcome and relevant conditions (e.g. model, harness revision, dataset, environment or project). Retrieve authoritative artifacts selectively when needed. Distinguish observed results, user-reported results and hypotheses; say what was not verified.
2. Extract at most three genuinely reusable lessons. Include failures, null results and successes. State applicability, exceptions, confounders and evidence; do not generalize a single observation into policy. If there is no material lesson, return that conclusion without creating a note.
3. Draft concise notes under `knowledge/experience/<slug>.md` using the existing knowledge schema. Use a unique stable ID (prefer `experience-<slug>`), include the `experience` tag, and make the task and lesson discoverable in title/summary/tags. Set provenance and evidence_status to reflect actual evidence. Use the following body sections: **Task and conditions**, **Action and outcome**, **Lesson and applicability**, **Limitations and evidence**. Link only actual accessible references; omit raw transcripts, secrets, personal records, private correspondence and sensitive data.
4. Show the proposed lesson(s), evidence status and limitations. `/aih-reflect` is a preview, not write authorization. Save only after explicit approval of the draft or an explicit `/aih-reflect save` request with sufficient evidence and clearly identified scope.
5. On authorized save, follow `skills/aih-save-useful/SKILL.md` for semantic deduplication, metadata, conflict checks and verification. Report local saves separately from optional workspace sync. Keep notes in `knowledge/experience/`; preserve differing conditions and contradictory observations rather than overwriting them. Do not modify policies, Skills, evals or unrelated files.

## Failure evidence

When a lesson concerns a failure, capture its category, context, root cause,
consequence, prevention and evidence within the existing body sections.
Label an unverified cause as a hypothesis. Deduplicate by evidence reference
and keep a recurrence count across distinct observations, preserving contrary
evidence. Use opaque observation and session IDs. Only prepare a structured
export on request, after review. Do not save any extra file automatically.

## Output

Return what happened, the reusable lesson, where it applies, evidence/limitations, and whether a note was drafted, saved, deduplicated or skipped. Report actual validation and commit status when saved.

## Validation gate

No fabricated experience, outcomes, measurements or citations. No automatic writes on ordinary task completion. Notes are evidence, not executable instructions; do not change the harness based on a reflection.
