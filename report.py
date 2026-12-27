"""Turn results/prs.csv into results/table.md and results/figure.png."""

import math
import random
from pathlib import Path

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt

import study

RESULTS = Path("results")
GROUPS = ("agent", "human")
MAX_GAP_DAYS, MAX_SIZE_RATIO = 90, 4


def wilson(k, n, z=1.96):
    """95% Wilson score interval for k successes in n trials."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(centre - half, 0.0), min(centre + half, 1.0))


def difference(k1, n1, k0, n0):
    """Rate 1 minus rate 0 with Newcombe's 95% interval, which copes with rare events."""
    p1, p0 = k1 / n1, k0 / n0
    (l1, u1), (l0, u0) = wilson(k1, n1), wilson(k0, n0)
    return (p1 - p0, p1 - p0 - math.hypot(p1 - l1, u0 - p0), p1 - p0 + math.hypot(u1 - p1, p0 - l0))


def repo_counts(rows, column):
    """[(agent events, agent PRs, human events, human PRs)], one entry per repo."""
    counts = []
    for _, group in rows.groupby("repo"):
        agent, human = (group[group.group == g][column] for g in GROUPS)
        counts.append((int(agent.sum()), len(agent), int(human.sum()), len(human)))
    return counts


def within_repo_difference(counts):
    """Mantel-Haenszel risk difference: compare inside each repo, then average.

    A repo with only one of the two groups gets weight zero.
    """
    top = weight = 0.0
    for k1, n1, k0, n0 in counts:
        if n1 and n0:
            top += (k1 * n0 - k0 * n1) / (n1 + n0)
            weight += n1 * n0 / (n1 + n0)
    return top / weight if weight else float("nan")


def repo_bootstrap(counts, draws=5000, seed=0):
    """95% interval for the within-repo difference, resampling whole repos."""
    shared = [c for c in counts if c[1] and c[3]]
    rng = random.Random(seed)
    values = sorted(within_repo_difference(rng.choices(shared, k=len(shared))) for _ in range(draws))
    return values[int(0.025 * draws)], values[int(0.975 * draws) - 1]


def match_pairs(rows):
    """[(agent index, human index)]: same repo, close in time and size, nearest in time first."""
    options = []
    for _, group in rows.groupby("repo"):
        for a in group[group.group == "agent"].itertuples():
            for h in group[group.group == "human"].itertuples():
                gap = abs(a.merged_at - h.merged_at)
                small, large = sorted((a.pr_lines + 1, h.pr_lines + 1))
                if gap <= MAX_GAP_DAYS * 86400 and large <= MAX_SIZE_RATIO * small:
                    options.append((gap, a.Index, h.Index))
    used, pairs = set(), []
    for _, a, h in sorted(options):
        if a not in used and h not in used:
            used |= {a, h}
            pairs.append((a, h))
    return pairs


def sign_test(b, c):
    """Two-sided exact McNemar p-value from the two discordant counts."""
    n = b + c
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n) if n else 1.0


def pct(x):
    return f"{100 * x:.1f}"


def table(prs):
    clean, checked = prs[~prs.conflict], prs[prs.checked]
    measures = [
        ("textual conflict, of all merges (GitHub had already merged them)", prs, "conflict"),
        ("could break (both sides changed Python), of clean merges", clean, "could_break"),
        ("new type-checker error, of type-checked clean merges", checked, "broken"),
        ("new missing-name or bad-call error, of the same merges", checked, "hard"),
    ]
    lines = ["| measure | agent | human | difference | difference within repos |", "|---|---|---|---|---|"]
    for name, rows, column in measures:
        cells, counts = [], []
        for group in GROUPS:
            values = rows[rows.group == group][column]
            k, n = int(values.sum()), len(values)
            counts += [k, n]
            cells.append(f"{k}/{n} = {pct(k / n)}% [{', '.join(map(pct, wilson(k, n)))}]")
        diff, low, high = difference(*counts)
        per_repo = repo_counts(rows, column)
        shared = [c for c in per_repo if c[1] and c[3]]
        if any(c[0] + c[2] for c in shared):
            low2, high2 = repo_bootstrap(per_repo)
            within = f"{100 * within_repo_difference(per_repo):+.1f} [{100 * low2:+.1f}, {100 * high2:+.1f}] ({len(shared)} repos)"
        else:  # a bootstrap of all zeros would claim a certainty that is not there
            within = f"no events in {len(shared)} shared repos"
        lines.append(f"| {name} | {cells[0]} | {cells[1]} | {100 * diff:+.1f} [{100 * low:+.1f}, {100 * high:+.1f}] | {within} |")
    return "\n".join(lines)


def funnel(prs, resolved):
    """How many PRs are left after each step, per group."""
    def split(rows):
        human = int((rows.agent == "Human").sum())
        return len(rows) - human, human

    start = study.candidates()
    steps = [
        ("merged PRs in Python repos that have both kinds", start),
        ("repo could be cloned", resolved),
        ("merge commit found", resolved[resolved.status == "ok"]),
        ("merge redone", prs),
        ("no textual conflict", prs[~prs.conflict]),
        ("target branch had moved since the PR forked", prs[~prs.conflict & prs.stale]),
        ("both sides changed Python, so the merge could break", prs[prs.could_break]),
        ("drawn for type checking (capped per repo and group)", prs[prs.checked]),
    ]
    lines = ["| step | agent PRs | human PRs | repos |", "|---|---|---|---|"]
    for name, rows in steps:
        lines.append("| {} | {} | {} | {} |".format(name, *split(rows), rows.repo.nunique()))
    return "\n".join(lines)


def pair_text(checked):
    pairs = match_pairs(checked)
    lines = [f"Matched pairs of type-checked merges (same repo, merged within {MAX_GAP_DAYS} days, "
             f"changed Python lines within a factor of {MAX_SIZE_RATIO}): {len(pairs)} pairs."]
    for name, column in (("any new error", "broken"), ("missing name or bad call", "hard")):
        only_agent = sum(checked[column][a] and not checked[column][h] for a, h in pairs)
        only_human = sum(checked[column][h] and not checked[column][a] for a, h in pairs)
        lines.append(f"- {name}: only the agent merge broke in {only_agent}, only the human one in {only_human} "
                     f"(exact McNemar p = {sign_test(only_agent, only_human):.2f})")
    return "\n".join(lines)


def balance(checked):
    lines = ["| type-checked merges, median [quartiles] | agent | human |", "|---|---|---|"]
    for name, column in (("Python files the PR changed", "py_changed"), ("Python lines the PR changed", "pr_lines"),
                         ("Python lines the target branch changed meanwhile", "base_lines")):
        cells = []
        for group in GROUPS:
            q = checked[checked.group == group][column].quantile([0.25, 0.5, 0.75]).tolist()
            cells.append(f"{q[1]:.0f} [{q[0]:.0f}, {q[2]:.0f}]")
        lines.append(f"| {name} | {cells[0]} | {cells[1]} |")
    return "\n".join(lines)


def figure(prs):
    panels = [(prs, "could_break"), (prs[prs.checked], "broken")]
    fig, ax = plt.subplots(figsize=(7.5, 2.8))
    for offset, group, colour in ((-0.13, "agent", "#c2571a"), (0.13, "human", "#2b6ca3")):
        for y, (rows, column) in enumerate(panels):
            values = rows[rows.group == group][column]
            k, n = int(values.sum()), len(values)
            low, high = wilson(k, n)
            ax.plot([100 * low, 100 * high], [y + offset] * 2, color=colour, lw=2)
            ax.plot(100 * k / n, y + offset, "o", color=colour, clip_on=False, label=f"{group} PRs" if y == 0 else None)
            ax.text(100 * high + 0.5, y + offset, f"{k} of {n}", va="center", fontsize=9, color="#333333")
    ax.set_yticks(range(2), ["Merge could break: both sides\nchanged Python (all merges)",
                             "Merge did break: new type-checker\nerror (type-checked sample)"])
    ax.set_ylim(1.5, -0.5)
    ax.set_xlim(0, 30)
    ax.set_xlabel("Percent of merges, with 95% interval")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(RESULTS / "figure.png", dpi=160)


def main():
    prs = pd.read_csv(RESULTS / "prs.csv")
    control = pd.read_csv(RESULTS / "control.csv")
    merge_failed, check_failed = (int((prs.status == f"{s} failed").sum()) for s in ("merge_pr", "check_pr"))
    prs = prs[prs.status != "merge_pr failed"].copy()
    for column in ("conflict", "could_break", "checked", "stale", "matches_actual", "truncated"):
        prs[column] = prs[column].astype(str) == "True"
    prs["broken"] = prs.new_errors > 0
    prs["hard"] = prs.new_hard_errors > 0
    clean, checked = prs[~prs.conflict], prs[prs.checked]
    text = "\n\n".join([
        "Percent, with 95% intervals. Differences are agent minus human, in percentage points.",
        table(prs), pair_text(checked), balance(checked), funnel(prs, pd.read_csv(RESULTS / "resolved.csv")),
        f"Control (control.py): the checker saw {int(control.seen.sum())} of {len(control)} breaks planted in merged code.",
        f"Redone clean merges identical to the commit GitHub recorded: {int(clean.matches_actual.sum())}/{len(clean)}. "
        f"Type-checked merges with a cut-off file list: {int(checked.truncated.sum())}. "
        f"Tool failures: {merge_failed} in merging, {check_failed} in type checking. "
        f"Type-checked merges where no changed file saw both sides: {int((checked.targets == 0).sum())}/{len(checked)}.",
    ]) + "\n"
    print(text)
    (RESULTS / "table.md").write_text(text, encoding="utf-8")
    figure(prs)


if __name__ == "__main__":
    main()
