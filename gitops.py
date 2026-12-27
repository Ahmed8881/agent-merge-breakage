"""Small wrappers around git: find where a PR was merged, merge it, read trees."""

import os
import re
import subprocess

ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}


def git(repo, *args, data=None, check=True, timeout=900):
    proc = subprocess.run(
        ["git", "-c", "core.longpaths=true", "-C", str(repo), *args],
        input=data, capture_output=True, env=ENV, timeout=timeout,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:3])}: {proc.stderr.decode(errors='replace')[-400:]}")
    return proc


def out(repo, *args, **kw):
    return git(repo, *args, **kw).stdout.decode("utf-8", errors="replace").strip()


def read_log(repo):
    """{sha: (parents, committer_time, subject)} for every commit on a remote branch."""
    text = out(repo, "log", "--remotes", "--format=%H%x00%P%x00%ct%x00%s")
    log = {}
    for line in text.split("\n"):
        sha, parents, when, subject = line.split("\x00", 3)
        log[sha] = (parents.split(), int(when), subject)
    return log


def find_merge(log, number, merged_at, head_subjects):
    """Return (base_sha, result_sha): the branch just before and just after the PR merged.

    Handles merge commits, squash merges and rebase merges. Returns None if unsure.
    """
    tag = re.compile(rf"^Merge pull request #{number}\b|\(#{number}\)\s*$")
    hits = [s for s, (_, t, subj) in log.items() if abs(t - merged_at) <= 120 and tag.search(subj)]
    if not hits:
        hits = [s for s, (_, t, subj) in log.items()
                if abs(t - merged_at) <= 3 and subj in head_subjects]
    parents_of_hits = {p for s in hits for p in log[s][0]}
    tips = [s for s in hits if s not in parents_of_hits]
    if len(tips) != 1:
        return None
    result = tips[0]
    parents, when, _ = log[result]
    if len(parents) > 1:
        return parents[0], result
    # Rebase merge: walk past the other commits replayed at the same instant.
    while parents and parents[0] in log:
        above, t, subj = log[parents[0]]
        if t != when or subj not in head_subjects:
            break
        parents = above
    return (parents[0], result) if parents else None


def merge_tree(repo, base, head):
    """Merge without a checkout. Returns (tree_oid, conflicted)."""
    proc = git(repo, "merge-tree", "--write-tree", "--no-messages", base, head, check=False)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"merge-tree: {proc.stderr.decode(errors='replace')[-400:]}")
    return proc.stdout.decode().split("\n")[0], proc.returncode == 1


def python_files(repo, tree):
    """{path: blob_oid} for regular .py/.pyi files, plus project dirs (with setup.py etc.)."""
    files, roots = {}, set()
    for entry in git(repo, "ls-tree", "-r", "-z", "--full-tree", tree).stdout.split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, _, oid = meta.decode().split()
        path = path.decode("utf-8", errors="replace")
        if mode not in ("100644", "100755"):
            continue
        if path.endswith((".py", ".pyi")):
            files[path] = oid
        if path.rsplit("/", 1)[-1] in ("setup.py", "pyproject.toml"):
            roots.add(path.rsplit("/", 1)[0] if "/" in path else ".")
    return files, roots


def changed_python(repo, old, new):
    text = git(repo, "diff", "--name-only", "--no-renames", "-z", old, new).stdout
    return {p.decode("utf-8", errors="replace") for p in text.split(b"\0")
            if p.endswith((b".py", b".pyi"))}


def python_lines(repo, old, new):
    """Python lines added plus deleted between two commits."""
    rows = out(repo, "diff", "--numstat", "--no-renames", old, new, "--", "*.py", "*.pyi").split("\n")
    return sum(int(n) for row in rows for n in row.split("\t")[:2] if n.isdigit())


def prefetch(repo, oids):
    """Download many blobs of a blobless clone in one request."""
    if oids and git(repo, "remote", check=False).stdout.strip():
        git(repo, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin", "--no-tags",
            "--no-write-fetch-head", "--recurse-submodules=no", "--filter=blob:none",
            "--stdin", data="".join(o + "\n" for o in oids).encode())


def read_blobs(repo, oids):
    """{oid: bytes}."""
    oids = list(oids)
    stream = git(repo, "cat-file", "--batch", data="".join(o + "\n" for o in oids).encode()).stdout
    blobs, pos = {}, 0
    for oid in oids:
        end = stream.index(b"\n", pos)
        header = stream[pos:end].split()
        if header[-1] == b"missing":
            raise RuntimeError(f"missing blob {oid}")
        size = int(header[2])
        blobs[oid] = stream[end + 1:end + 1 + size]
        pos = end + size + 2
    return blobs
