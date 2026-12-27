"""Can the type checker see a broken merge in these repos at all?

For each type-checked merge, take one name that a changed file imports from another file
of the same repo, rename its definition in the merged code only, and check again. This is
what a merge looks like when one side renames a function the other side still uses.

    python control.py    # needs the work/ folder from study.py; writes results/control.csv
"""

import json
import random
import re
import sys

import pandas as pd

import gitops
import study
import typecheck


def imported_definitions(target, files, read):
    """[(defining file, name)] for functions and classes that target imports from this repo."""
    by_name = {}
    for path in files:
        for name in typecheck.import_names_of(path):
            by_name.setdefault(name, []).append(path)
    found = []
    for dotted in sorted(typecheck.imported_names(target, read(target))):
        module, _, name = dotted.rpartition(".")
        for path in by_name.get(module, []):
            if path != target and re.search(rf"^(async def|def|class) {name}\b".encode(), read(path), re.M):
                found.append((path, name))
    return found


def rename_definition(source, name):
    return re.sub(rf"^(async def|def|class) {name}\b".encode(), rb"\1 renamed_by_control", source, flags=re.M)


def plant(row, rng, env_dir):
    """Returns None if this merge offers no import to break, else whether the break was seen."""
    repo = study.repo_dir(row["repo"])
    files, roots = gitops.python_files(repo, row["tree"])
    blobs = gitops.read_blobs(repo, set(files.values()))
    changed = (gitops.changed_python(repo, row["fork"], row["head"])
               | gitops.changed_python(repo, row["fork"], row["base"])) & files.keys()
    options = [(t, *d) for t in sorted(changed) for d in imported_definitions(t, files, lambda p: blobs[files[p]])]
    if not options:
        return None
    target, path, name = rng.choice(options)
    root = study.WORK / "control"
    study.remove(root)
    root.mkdir(parents=True)
    typecheck.sync_tree(root, files, {}, blobs)
    extra = sorted(roots | {f"{r}/src" for r in roots})
    before = typecheck.run_pyright(root, [target], extra, env_dir)
    with open(typecheck.long_path(root / path), "wb") as handle:
        handle.write(rename_definition(blobs[files[path]], name))
    after = typecheck.run_pyright(root, [target], extra, env_dir)
    new = typecheck.new_errors(before, before, before, after)
    return {"target": target, "renamed_in": path, "name": name, "seen": bool(new),
            "seen_as_hard": any(rule in typecheck.HARD_RULES for _, rule, _ in new)}


def main(limit=30):
    sys.stdout.reconfigure(encoding="utf-8")
    prs = pd.read_csv(study.RESULTS / "prs.csv")
    rows = prs[prs.checked].to_dict("records")
    rng = random.Random(0)
    rng.shuffle(rows)
    env_dir, results, skipped, repos = typecheck.empty_env(study.WORK), [], 0, set()
    for row in rows:  # one merge per repo, so no repo dominates
        if row["repo"] in repos:
            continue
        if len(results) == limit:
            break
        repos.add(row["repo"])
        answer = plant(row, rng, env_dir)
        if answer is None:
            skipped += 1
            continue
        results.append({"repo": row["repo"], "number": row["number"], **answer})
        print(row["repo"], json.dumps(answer), flush=True)
    study.remove(study.WORK / "control")
    frame = pd.DataFrame(results)
    frame.to_csv(study.RESULTS / "control.csv", index=False)
    print(f"seen {frame.seen.sum()}/{len(frame)}, as missing name or bad call {frame.seen_as_hard.sum()}; "
          f"{skipped} merges had nothing to break")


if __name__ == "__main__":
    main()
