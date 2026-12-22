# Weekly review prompt

Read weekly.json from the authorized private metrics branch or a local report I provide. Pin the branch revision when available. Report through_utc, exact bounds of current and previous, missing coverage and invalid_event_files. Weeks start Sunday at 09:00 UTC. Identify any gap to the requested interval. Never compare a partial week to a full week as if they were equal.

Separate self-reported tasks, errors including recovered failures, primary skills and harness revisions from Codex turns, observed requests, request errors, usage coverage and tokens. Keep Antigravity and Claude observations separate. Show project commits, PRs, CI and reruns only with confirmed coverage. Do not count maintenance commits in the metrics branch as progress.

Show available Codex input, cached and uncached input, output, reasoning within output, cache hit percentage and observed compactions with turns_with_* coverage. Use cache_measured_input_tokens as the denominator for cache_hit_ratio. Combine matching sums across intervals before dividing. Treat missing data and zero denominators as unknown. Avoid inferring cost or savings from counts.

Use only approved evidence. Distinguish completed outcomes from activity. Do not infer acceptance or productivity from stop counts. Give at most three justified next actions and one experiment to test a suspected improvement. Do not edit notes, report this review as a task or change settings.
