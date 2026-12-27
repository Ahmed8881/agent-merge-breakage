"""Run Pyright over the base, head and merged trees and keep errors only the merge has."""

import ast
import json
import os
import re
import subprocess
import sys
import venv
import warnings
from collections import Counter
from functools import lru_cache
from pathlib import Path

import gitops

MAX_TARGETS = 300
# Rules that mean a name, module or call signature is not there. The rest are type
# disagreements that often run fine. "" is a syntax error. Fixed before the full run.
HARD_RULES = {"", "reportAttributeAccessIssue", "reportCallIssue", "reportMissingImports",
              "reportUndefinedVariable"}


def module_name(path):
    parts = path.rsplit(".", 1)[0].split("/")
    return parts[:-1] if parts[-1] == "__init__" else parts


@lru_cache(maxsize=200_000)
def imported_names(path, source):
    """Dotted names a file imports, with relative imports resolved against its path."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return set()
    package = path.split("/")[:-1]
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:  # "import a.b.c" also loads a and a.b
                parts = a.name.split(".")
                names.update(".".join(parts[:i + 1]) for i in range(len(parts)))
        elif isinstance(node, ast.ImportFrom):
            prefix = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join(prefix + ([node.module] if node.module else []))
            names.add(module)
            names.update(f"{module}.{a.name}".lstrip(".") for a in node.names)
    return names


def import_names_of(path):
    """Names a file can be imported by: "src/pkg/mod.py" is "src.pkg.mod", "pkg.mod" or "mod"."""
    parts = module_name(path)
    return {".".join(parts[i:]) for i in range(len(parts))} - {""}


def pick_targets(ours, theirs, sources):
    """Files where a merge-only error can show up. Returns (paths, truncated).

    Such a file sees changes from both sides, in itself or through its imports. If it
    sees only one side, its errors are the ones that side already has. Files that are
    neither changed nor import a changed file directly are left out to bound the cost.
    """
    by_name = {}
    for path in sources:
        for name in import_names_of(path):
            by_name.setdefault(name, set()).add(path)
    importers = {}
    for path, versions in sources.items():
        for name in set().union(*(imported_names(path, v) for v in versions)):
            for target in by_name.get(name, ()):
                importers.setdefault(target, set()).add(path)

    def sees(changed):
        reached, queue = set(changed), list(changed)
        while queue:
            for path in importers.get(queue.pop(), ()):
                if path not in reached:
                    reached.add(path)
                    queue.append(path)
        return reached

    changed = ours | theirs
    near = changed.union(*(importers.get(path, set()) for path in changed))
    both = sees(ours) & sees(theirs) & near
    targets = sorted(both & changed) + sorted(both - changed)
    return targets[:MAX_TARGETS], len(targets) > MAX_TARGETS


def long_path(path):
    text = os.path.abspath(path)
    return "\\\\?\\" + text if os.name == "nt" else text


def sync_tree(root, wanted, current, blobs):
    """Make `root` hold exactly the files in `wanted` ({path: oid})."""
    for path in current.keys() - wanted.keys():
        os.remove(long_path(root / path))
    for path, oid in wanted.items():
        if current.get(path) != oid:
            target = long_path(root / path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as handle:
                handle.write(blobs[oid])


def empty_env(work):
    """An empty venv, so Pyright never resolves imports from this project's packages."""
    path = Path(work) / "emptyenv"
    if not path.exists():
        venv.create(path, with_pip=False)
    return path


def run_pyright(root, targets, extra_paths, env_dir):
    """Counter of (file, rule, message) for error diagnostics."""
    config = {
        "include": targets, "typeCheckingMode": "basic", "pythonVersion": "3.12",
        "pythonPlatform": "Linux", "extraPaths": extra_paths,
        "venvPath": str(env_dir.parent.resolve()), "venv": env_dir.name,
    }
    (root / "pyrightconfig.json").write_text(json.dumps(config), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "pyright", "--outputjson", "-p", str(root.resolve())],
        capture_output=True, timeout=420, cwd=env_dir.parent,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"pyright exit {proc.returncode}: {proc.stderr.decode(errors='replace')[-300:]}")
    report = json.loads(proc.stdout.decode("utf-8"))
    return count_errors(report, root)


def count_errors(report, root):
    prefix = root.resolve().as_posix().lower() + "/"
    errors = Counter()
    for d in report["generalDiagnostics"]:
        if d["severity"] != "error":
            continue
        file = d["file"].replace("\\", "/")
        if file.lower().startswith(prefix):
            file = file[len(prefix):]
        message = re.sub(r"\bline \d+", "line N", d["message"])
        message = message.replace(str(root.resolve()), "<root>")
        errors[(file, d.get("rule", ""), message)] += 1
    return errors


def excess(base, head, fork, merged):
    """Counts in merged beyond what the two sides explain, each alone or added together."""
    return {k: extra for k, n in merged.items()
            if (extra := n - max(base[k], head[k], base[k] + head[k] - fork[k])) > 0}


def new_errors(base, head, fork, merged):
    """Errors the merge itself created.

    An error must be in excess in its file and also across all files, so that one
    that only moved with a renamed file is not counted.
    """
    def across_files(errors):
        total = Counter()
        for (_, rule, message), n in errors.items():
            total[rule, message] += n
        return total

    overall = excess(*map(across_files, (base, head, fork, merged)))
    return {k: n for k, n in excess(base, head, fork, merged).items() if k[1:] in overall}


def check_merge(repo, trees, ours, theirs, work):
    """trees maps base, head, merged and fork to tree or commit ids. Returns (new errors, info)."""
    listings = {name: gitops.python_files(repo, tree) for name, tree in trees.items()}
    oids = {oid for files, _ in listings.values() for oid in files.values()}
    gitops.prefetch(repo, oids)
    blobs = gitops.read_blobs(repo, oids)

    sources = {}
    for files, _ in listings.values():
        for path, oid in files.items():
            sources.setdefault(path, set()).add(blobs[oid])
    targets, truncated = pick_targets(ours & sources.keys(), theirs & sources.keys(), sources)
    info = {"targets": len(targets), "truncated": truncated}
    if not targets:
        return {}, info

    env_dir = empty_env(work)
    root = Path(work) / "t" / Path(repo).name
    current, results = {}, {}
    if root.exists():
        current = json.loads((root.parent / f"{root.name}.json").read_text())
    root.mkdir(parents=True, exist_ok=True)
    manifest = root.parent / f"{root.name}.json"
    for name, (files, roots) in listings.items():
        # The fork point can only clear suspects, so skip it when there are none.
        if name == "fork" and all(n <= max(results["base"][k], results["head"][k])
                                  for k, n in results["merged"].items()):
            results[name] = Counter()
            continue
        sync_tree(root, files, current, blobs)
        current = files
        manifest.write_text(json.dumps(current))
        extra = sorted(roots | {f"{r}/src" for r in roots})
        present = [t for t in targets if t in files]
        results[name] = run_pyright(root, present, extra, env_dir) if present else Counter()
    return new_errors(*(results[n] for n in ("base", "head", "fork", "merged"))), info
