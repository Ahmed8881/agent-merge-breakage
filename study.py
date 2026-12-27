"""Agent vs human merged PRs from AIDev: textual conflicts and clean-but-broken merges.

    python study.py resolve    # clone repos, locate each PR's merge
    python study.py analyze    # redo every merge, type check the ones that could break
    python report.py           # table and figure from results/prs.csv
"""

import argparse
import csv
import json
import random
import shutil
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import pandas as pd

import gitops
import typecheck

REVISION = "7bb7ab5edb9c"  # last AIDev revision that ships the human PR table
DATA, WORK, RESULTS = Path("data"), Path("work"), Path("results")
AUTOMATED_TITLE = ": run up-to-date pipeline ["
CAP = 3  # type checks per repo and group, set from the pilot so a full run takes about an hour
SHALLOW_SINCE = "2024-09-01"  # a few months before the oldest PR in the data

csv.field_size_limit(10**7)


def load_table(name):
    path = DATA / f"{name}.parquet"
    if not path.exists():
        DATA.mkdir(exist_ok=True)
        urllib.request.urlretrieve(
            f"https://huggingface.co/datasets/hao-li/AIDev/resolve/{REVISION}/{name}.parquet", path)
    return pd.read_parquet(path)


def candidates():
    """Merged PRs from Python repos that have at least one agent and one human PR.

    Scheduled connector updates by one repo's script are labelled Human in AIDev; they are dropped.
    """
    repos = load_table("all_repository")
    python = set(repos[repos.language == "Python"].url)
    frames = []
    for name in ("pull_request", "human_pull_request"):
        df = load_table(name)
        df = df[df.repo_url.isin(python) & df.merged_at.notna()]
        df = df[~df.user.fillna("").str.endswith("[bot]") | (name == "pull_request")]
        df = df[~df.title.fillna("").str.contains(AUTOMATED_TITLE, regex=False)]
        frames.append(df[["repo_url", "number", "agent", "merged_at"]])
    agent, human = frames
    both = set(agent.repo_url) & set(human.repo_url)
    rows = pd.concat([agent, human])
    rows = rows[rows.repo_url.isin(both)].drop_duplicates(["repo_url", "number"])
    rows["repo"] = rows.repo_url.str.split("/repos/").str[1]
    return rows


def repo_dir(repo):
    return WORK / "r" / repo.replace("/", "__")


def timestamp(text):
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


def fetch_heads(path, numbers):
    specs = [f"+refs/pull/{n}/head:refs/pr/{n}" for n in numbers]
    base = ["fetch", "--no-tags", "--filter=blob:none", "origin"]
    for i in range(0, len(specs), 80):
        chunk = specs[i:i + 80]
        if gitops.git(path, *base, *chunk, check=False).returncode != 0:
            for spec in chunk:  # one deleted ref fails the whole batch
                gitops.git(path, *base, spec, check=False)


def remove(path):
    if path.exists():  # git marks object files read-only, which Windows refuses to delete
        shutil.rmtree(path, onerror=lambda f, p, _: (Path(p).chmod(0o700), f(p)))


def clone(repo, path):
    """Blobless clone. Very large repos get a second try: default branch only, recent history."""
    for history in ([], [f"--shallow-since={SHALLOW_SINCE}", "--single-branch"]):
        remove(path)
        try:
            gitops.git(path.parent, "clone", "--quiet", "--filter=blob:none", "--no-checkout",
                       *history, f"https://github.com/{repo}.git", path.name, timeout=1200)
            return
        except (RuntimeError, subprocess.TimeoutExpired):
            if history:
                raise


def resolve_repo(repo, prs):
    """Clone and, for each PR, record base, head and the commit it actually produced."""
    path = repo_dir(repo)
    done = path / "resolved.json"
    if done.exists():
        return json.loads(done.read_text())
    path.parent.mkdir(parents=True, exist_ok=True)
    clone(repo, path)
    fetch_heads(path, [int(n) for n in prs.number])
    log = gitops.read_log(path)
    rows = []
    for pr in prs.itertuples():
        row = {"repo": repo, "number": int(pr.number), "agent": pr.agent,
               "merged_at": timestamp(pr.merged_at), "status": "ok"}
        rows.append(row)
        head = gitops.out(path, "rev-parse", "--verify", "-q", f"refs/pr/{pr.number}", check=False)
        if not head:
            row["status"] = "no_head_ref"
            continue
        subjects = set(gitops.out(path, "log", "--format=%s", "-n", "100", head,
                                  "--not", "--remotes", check=False).split("\n"))
        subjects.add(log[head][2] if head in log else gitops.out(path, "log", "-1", "--format=%s", head))
        found = gitops.find_merge(log, int(pr.number), row["merged_at"], subjects - {""})
        if not found:
            row["status"] = "merge_not_found"
            continue
        base, result = found
        if len(log[result][0]) > 1:
            head = log[result][0][1]
        fork = gitops.out(path, "merge-base", base, head, check=False)
        if not fork:
            row["status"] = "no_merge_base"
            continue
        row.update(base=base, head=head, result=result, fork=fork,
                   py_changed=len(gitops.changed_python(path, fork, head)))
    done.write_text(json.dumps(rows))
    return rows


def resolve(workers):
    rows = candidates()
    groups = list(rows.groupby("repo"))
    print(f"{len(rows)} merged PRs in {len(groups)} repos", flush=True)
    resolved, failures, start = [], {}, time.time()
    with ThreadPoolExecutor(workers) as pool:
        jobs = {pool.submit(resolve_repo, repo, prs): repo for repo, prs in groups}
        for i, job in enumerate(as_completed(jobs), 1):
            try:
                resolved += job.result()
            except Exception as error:  # a repo that is gone or too slow is recorded, not hidden
                failures[jobs[job]] = str(error)[-300:]
            print(f"[{i}/{len(groups)}] {jobs[job]} {time.time() - start:.0f}s", flush=True)
    RESULTS.mkdir(exist_ok=True)
    pd.DataFrame(resolved).sort_values(["repo", "number"]).to_csv(RESULTS / "resolved.csv", index=False)
    (RESULTS / "repo_failures.json").write_text(json.dumps(failures, indent=1))


def merge_pr(path, row):
    """Merge one PR onto the target branch as it was, and say whether the result could be broken."""
    base, head, fork = row["base"], row["head"], row["fork"]
    tree, conflict = gitops.merge_tree(path, base, head)
    # If only one side touched Python, the merged Python files equal that side's files,
    # so the merge cannot add a Python error and there is nothing to check.
    could_break = not conflict and bool(gitops.changed_python(path, fork, head)
                                        and gitops.changed_python(path, fork, base))
    result = {"tree": tree, "stale": fork != base, "conflict": conflict, "could_break": could_break,
              "matches_actual": not conflict and tree == gitops.out(path, "rev-parse", f"{row['result']}^{{tree}}")}
    if could_break:
        result.update(pr_lines=gitops.python_lines(path, fork, head),
                      base_lines=gitops.python_lines(path, fork, base))
    return result


def check_pr(path, row):
    """Type check one merge from merge_pr and count the errors only the merged code has."""
    trees = {"base": row["base"], "head": row["head"], "merged": row["tree"], "fork": row["fork"]}
    ours = gitops.changed_python(path, row["fork"], row["head"])
    theirs = gitops.changed_python(path, row["fork"], row["base"])
    new, info = typecheck.check_merge(path, trees, ours, theirs, WORK)
    return {"checked": True, "new_errors": sum(new.values()),
            "new_hard_errors": sum(n for (_, rule, _), n in new.items() if rule in typecheck.HARD_RULES),
            **info,
            "errors": [{"file": f, "rule": r, "message": m, "count": n} for (f, r, m), n in sorted(new.items())]}


def saved_step(step, row):
    """Run a step on one PR, or return its saved answer. Failures are recorded and retried next run."""
    saved = WORK / step.__name__ / f"{row['repo'].replace('/', '__')}__{row['number']}.json"
    if saved.exists():
        return {**row, **json.loads(saved.read_text(encoding="utf-8"))}
    start = time.time()
    try:
        result = step(repo_dir(row["repo"]), row)
    except Exception as error:
        return {**row, "status": f"{step.__name__} failed", "failure": str(error)[-300:].replace("\n", " ")}
    result["seconds"] = round(time.time() - start, 1)
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(result), encoding="utf-8")
    return {**row, **result}


def pick_checks(rows, cap):
    """Random sample of merges to type check: at most `cap` agent and `cap` human ones in this repo."""
    picked = set()
    for group in ("agent", "human"):
        numbers = sorted(r["number"] for r in rows if r.get("could_break") and r["group"] == group)
        picked.update(random.Random(f"{rows[0]['repo']} {group}").sample(numbers, min(cap, len(numbers))))
    return picked


def analyze_repo(rows, cap):
    rows = [saved_step(merge_pr, r) for r in rows]
    picked = pick_checks(rows, cap)
    return [saved_step(check_pr, r) if r["number"] in picked else r for r in rows]


def analyze(workers, cap, limit_repos):
    resolved = pd.read_csv(RESULTS / "resolved.csv")
    ok = resolved[resolved.status == "ok"].assign(
        group=lambda d: d.agent.eq("Human").map({True: "human", False: "agent"}), checked=False)
    groups = {repo: rows.to_dict("records") for repo, rows in ok.groupby("repo")}
    if limit_repos:  # pilot: an evenly spaced sample of repos
        names = sorted(groups)
        groups = {n: groups[n] for n in names[:: max(len(names) // limit_repos, 1)][:limit_repos]}
    print(f"{sum(map(len, groups.values()))} PRs in {len(groups)} repos", flush=True)
    remove(WORK / "t")  # an interrupted run can leave a half-written checkout
    start, done = time.time(), []
    with ThreadPoolExecutor(workers) as pool:  # one worker per repo: its merges share a checkout
        jobs = {pool.submit(analyze_repo, rows, cap): repo for repo, rows in groups.items()}
        for i, job in enumerate(as_completed(jobs), 1):
            rows = job.result()
            done += rows
            print(f"[{i}/{len(groups)}] {jobs[job]} prs={len(rows)} checked={sum(r['checked'] for r in rows)} "
                  f"broken={sum(r.get('new_errors', 0) > 0 for r in rows)} "
                  f"failed={sum(r['status'] != 'ok' for r in rows)} {time.time() - start:.0f}s", flush=True)
    done.sort(key=lambda r: (r["repo"], r["number"]))
    suffix = "_pilot" if limit_repos else ""
    pd.DataFrame(done).drop(columns="errors", errors="ignore").to_csv(RESULTS / f"prs{suffix}.csv", index=False)
    with open(RESULTS / f"flags{suffix}.jsonl", "w", encoding="utf-8") as handle:
        for row in done:
            if row.get("errors"):
                handle.write(json.dumps(row) + "\n")
    print(f"analyze took {time.time() - start:.0f}s")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["resolve", "analyze"])
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--cap", type=int, default=CAP, help="merges to type check per repo and group")
    parser.add_argument("--pilot", type=int, default=0, help="only this many repos")
    args = parser.parse_args()
    if args.step == "resolve":
        resolve(args.workers)
    else:
        analyze(args.workers, args.cap, args.pilot)


if __name__ == "__main__":
    main()
