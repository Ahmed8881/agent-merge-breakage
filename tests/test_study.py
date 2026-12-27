import subprocess
from collections import Counter

import pandas as pd
import pytest

import gitops
import report
import study
import typecheck


def commit(repo, files, message):
    for name, text in files.items():
        (repo / name).write_text(text, encoding="utf-8")
    gitops.git(repo, "add", "-A")
    gitops.git(repo, "commit", "-qm", message)
    return gitops.out(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    for key, value in [("user.name", "t"), ("user.email", "test"), ("core.autocrlf", "false")]:
        gitops.git(path, "config", key, value)
    commit(path, {"lib.py": "def area(w: int, h: int) -> int:\n    return w * h\n",
                  "use.py": "x = 1\n"}, "start")
    return path


def two_sides(repo, base_files, head_files):
    fork = gitops.out(repo, "rev-parse", "HEAD")
    gitops.git(repo, "checkout", "-qb", "pr")
    head = commit(repo, head_files, "pr change")
    gitops.git(repo, "checkout", "-q", "main")
    base = commit(repo, base_files, "main change")
    return {"base": base, "head": head, "fork": fork, "result": base}


def analyse(repo, row):
    row = {**row, **study.merge_pr(repo, row)}
    return {**row, **study.check_pr(repo, row)} if row["could_break"] else row


def test_clean_merge_that_breaks_is_flagged(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(study, "WORK", tmp_path / "work")
    row = two_sides(
        repo,
        {"lib.py": "def surface(w: int, h: int) -> int:\n    return w * h\n"},
        {"use.py": "from lib import area\n\nx = area(1, 2)\n"},
    )
    result = analyse(repo, row)
    assert not result["conflict"] and result["new_errors"] > 0
    assert any("area" in e["message"] for e in result["errors"])


def test_changed_signature_is_a_hard_error(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(study, "WORK", tmp_path / "work")
    row = two_sides(repo, {"lib.py": "def area(w: int) -> int:\n    return w * w\n"},
                    {"use.py": "from lib import area\n\nx = area(1, 2)\n"})
    result = analyse(repo, row)
    assert result["new_hard_errors"] == 1


def test_overlapping_edits_are_a_textual_conflict(repo):
    row = two_sides(repo, {"use.py": "x = 2\n"}, {"use.py": "x = 3\n"})
    result = analyse(repo, row)
    assert result["conflict"] and not result["could_break"]


def test_errors_explained_by_the_two_sides_are_not_new():
    old, fresh = ("a.py", "r", "old"), ("a.py", "r", "fresh")
    new = typecheck.new_errors(Counter({old: 1}), Counter({old: 2}), Counter({old: 1}),
                               Counter({old: 2, fresh: 1}))
    assert new == {fresh: 1}


def test_each_side_adding_the_same_message_is_not_a_merge_error():
    key = ("a.py", "r", "m")
    assert typecheck.new_errors(Counter({key: 1}), Counter({key: 1}), Counter(), Counter({key: 2})) == {}
    assert typecheck.new_errors(Counter({key: 1}), Counter({key: 1}), Counter(), Counter({key: 3})) == {key: 1}


def test_error_that_moved_with_a_renamed_file_is_not_new():
    # The PR adds an error in old.py while the base renames old.py to new.py.
    new = typecheck.new_errors(Counter(), Counter({("old.py", "r", "m"): 1}), Counter(),
                               Counter({("new.py", "r", "m"): 1}))
    assert new == {}


def test_find_merge_handles_merge_squash_and_rebase():
    log = {"base": ([], 100, "old"),
           "m": (["base", "side"], 500, "Merge pull request #7 from x/y"),
           "s": (["m"], 900, "Add thing (#8)"),
           "r1": (["s"], 1300, "first"),
           "r2": (["r1"], 1300, "second")}
    assert gitops.find_merge(log, 7, 501, set()) == ("base", "m")
    assert gitops.find_merge(log, 8, 900, set()) == ("m", "s")
    assert gitops.find_merge(log, 9, 1300, {"first", "second"}) == ("s", "r2")
    assert gitops.find_merge(log, 10, 5000, {"first"}) is None


def test_pairs_are_one_to_one_and_close_in_time_and_size():
    day = 86400
    rows = [("o/r", n, g, t * day, size) for n, g, t, size in [
        (1, "human", 0, 10), (2, "human", 50, 10), (3, "agent", 1, 12),
        (4, "agent", 51, 1000), (5, "agent", 400, 10)]]
    frame = pd.DataFrame(rows, columns=["repo", "number", "group", "merged_at", "pr_lines"])
    assert report.match_pairs(frame) == [(2, 0)]


def test_within_repo_difference_ignores_differences_between_repos():
    # Repo x breaks half the time and repo y never does, for both groups alike.
    rows = [("x", "agent", i % 2) for i in range(20)] + [("x", "human", i % 2) for i in range(4)]
    rows += [("y", "agent", 0) for _ in range(4)] + [("y", "human", 0) for _ in range(20)]
    frame = pd.DataFrame(rows, columns=["repo", "group", "broken"])
    assert report.within_repo_difference(report.repo_counts(frame, "broken")) == 0


def test_pooled_interval_is_wide_when_one_repo_holds_the_events():
    # 40 of 94 against 20 of 100 looks clear, but every agent event sits in one of ten repos.
    counts = [(40, 40, 2, 10)] + [(0, 6, 2, 10)] * 9
    low, high = report.pooled_bootstrap(counts, draws=1000)[2]
    assert low < 0 < high


def test_targets_are_files_that_see_changes_from_both_sides():
    sources = {"pkg/a.py": {b""}, "pkg/b.py": {b"from .a import f\n"}, "lib.py": {b""},
               "both.py": {b"import lib\nfrom pkg.b import f\n"}, "one.py": {b"import lib\n"}}
    # both.py reaches pkg/a.py through pkg/b.py; one.py only ever sees lib.py.
    assert typecheck.pick_targets({"pkg/a.py", "both.py"}, {"lib.py", "one.py"}, sources) == (["both.py"], False)
    assert typecheck.pick_targets({"pkg/a.py"}, {"lib.py"}, sources) == ([], False)


def test_type_check_sample_is_capped_per_group_and_repeatable():
    rows = [{"repo": "o/r", "number": n, "group": g, "could_break": n != 1}
            for n, g in enumerate(["agent"] * 6 + ["human"] * 2)]
    picked = study.pick_checks(rows, 3)
    assert len(picked) == 5 and {6, 7} <= picked and 1 not in picked
    assert picked == study.pick_checks(rows, 3)
