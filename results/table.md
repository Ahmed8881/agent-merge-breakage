Percent, with 95% intervals. Differences are agent minus human, in percentage points. Intervals resample whole repos, except in rows with no events, where merges are treated as independent.

| measure | agent | human | difference | difference within repos |
|---|---|---|---|---|
| textual conflict, of all merges (GitHub had already merged them) | 0/797 = 0.0% [0.0, 0.5] | 0/730 = 0.0% [0.0, 0.5] | +0.0 [-0.5, +0.5] | no events in 90 shared repos |
| could break (both sides changed Python), of clean merges | 168/797 = 21.1% [16.3, 26.4] | 116/730 = 15.9% [8.5, 27.1] | +5.2 [-5.5, +12.6] | +1.8 [-5.7, +8.5] (90 repos) |
| new type-checker error, of sampled merges that could break | 0/96 = 0.0% [0.0, 3.8] | 0/77 = 0.0% [0.0, 4.8] | +0.0 [-4.8, +3.8] | no events in 31 shared repos |
| the same, only merges Pyright was run on | 0/77 = 0.0% [0.0, 4.8] | 0/65 = 0.0% [0.0, 5.6] | +0.0 [-5.6, +4.8] | no events in 25 shared repos |
| new missing-name or bad-call error, of sampled merges that could break | 0/96 = 0.0% [0.0, 3.8] | 0/77 = 0.0% [0.0, 4.8] | +0.0 [-4.8, +3.8] | no events in 31 shared repos |

Repos with a break, counting each repo once: agent 0 of 54 repos, 95% interval 0.0 to 6.6%; human 0 of 40 repos, 95% interval 0.0 to 8.8%.

Matched pairs of sampled merges (same repo, merged within 90 days, changed Python lines within a factor of 4): 19 pairs.
- any new error: only the agent merge broke in 0, only the human one in 0 (exact McNemar p = 1.00)
- missing name or bad call: only the agent merge broke in 0, only the human one in 0 (exact McNemar p = 1.00)

| sampled merges, median [quartiles] | agent | human |
|---|---|---|
| Python files the PR changed | 2 [1, 3] | 2 [1, 6] |
| Python lines the PR changed | 40 [9, 114] | 32 [8, 212] |
| Python lines the target branch changed meanwhile | 140 [16, 845] | 243 [39, 611] |

Median merge date: agent 2025-06-10, human 2025-04-03.

| step | agent PRs | human PRs | repos |
|---|---|---|---|
| merged PRs in Python repos that have both kinds | 915 | 830 | 95 |
| repo could be cloned | 914 | 819 | 94 |
| merge commit found | 797 | 730 | 93 |
| merge redone | 797 | 730 | 93 |
| no textual conflict | 797 | 730 | 93 |
| target branch had moved since the PR forked | 350 | 219 | 71 |
| both sides changed Python, so the merge could break | 168 | 116 | 63 |
| drawn at random (capped per repo and group) | 96 | 77 | 63 |
| Pyright run: a changed file sees both sides | 77 | 65 | 59 |

Left out: 133 scheduled connector updates that AIDev labels as human.

Control (control.py): the checker saw 29 of 30 breaks planted in merged code.

Redone clean merges identical to the commit GitHub recorded: 1527/1527. Sampled merges with a cut-off file list: 0. Tool failures: 0 in merging, 0 in type checking. Sampled merges where no changed file saw both sides, so Pyright was not run: 31/173.
