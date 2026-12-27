Percent, with 95% intervals. Differences are agent minus human, in percentage points.

| measure | agent | human | difference | difference within repos |
|---|---|---|---|---|
| textual conflict, of all merges (GitHub had already merged them) | 0/797 = 0.0% [0.0, 0.5] | 0/863 = 0.0% [0.0, 0.4] | +0.0 [-0.4, +0.5] | no events in 90 shared repos |
| could break (both sides changed Python), of clean merges | 168/797 = 21.1% [18.4, 24.0] | 116/863 = 13.4% [11.3, 15.9] | +7.6 [+4.0, +11.3] | +3.2 [-4.1, +8.8] (90 repos) |
| new type-checker error, of type-checked clean merges | 0/96 = 0.0% [0.0, 3.8] | 0/77 = 0.0% [0.0, 4.8] | +0.0 [-4.8, +3.8] | no events in 31 shared repos |
| new missing-name or bad-call error, of the same merges | 0/96 = 0.0% [0.0, 3.8] | 0/77 = 0.0% [0.0, 4.8] | +0.0 [-4.8, +3.8] | no events in 31 shared repos |

Matched pairs of type-checked merges (same repo, merged within 90 days, changed Python lines within a factor of 4): 19 pairs.
- any new error: only the agent merge broke in 0, only the human one in 0 (exact McNemar p = 1.00)
- missing name or bad call: only the agent merge broke in 0, only the human one in 0 (exact McNemar p = 1.00)

| type-checked merges, median [quartiles] | agent | human |
|---|---|---|
| Python files the PR changed | 2 [1, 3] | 2 [1, 6] |
| Python lines the PR changed | 40 [9, 114] | 32 [8, 212] |
| Python lines the target branch changed meanwhile | 140 [16, 845] | 243 [39, 611] |

| step | agent PRs | human PRs | repos |
|---|---|---|---|
| merged PRs in Python repos that have both kinds | 915 | 963 | 95 |
| repo could be cloned | 914 | 952 | 94 |
| merge commit found | 797 | 863 | 93 |
| merge redone | 797 | 863 | 93 |
| no textual conflict | 797 | 863 | 93 |
| target branch had moved since the PR forked | 350 | 350 | 71 |
| both sides changed Python, so the merge could break | 168 | 116 | 63 |
| drawn for type checking (capped per repo and group) | 96 | 77 | 63 |

Control (control.py): the checker saw 29 of 30 breaks planted in merged code.

Redone clean merges identical to the commit GitHub recorded: 1660/1660. Type-checked merges with a cut-off file list: 0. Tool failures: 0 in merging, 0 in type checking. Type-checked merges where no changed file saw both sides: 31/173.
