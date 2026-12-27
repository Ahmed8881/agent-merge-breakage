# Do AI-written pull requests that merge cleanly still break code?

Two changes can merge without a textual conflict and still not work together. One side renames a function, the other adds a call to the old name, and git sees no problem. This project asks whether that happens more often for pull requests written by AI agents than for human ones in the same repositories. It uses merged pull requests to Python projects from the public AIDev dataset, from late December 2024 to July 2025.

## Answer

No such break turned up in either group, so this data shows no difference. It cannot rule out a small one.

| | agent PRs | human PRs |
|---|---|---|
| merges redone | 797 | 863 |
| merge could break: both sides changed Python | 168 (21.1%) | 116 (13.4%) |
| type checked (a random sample of those) | 96 | 77 |
| new type-checker error after merging | 0 (95% interval 0 to 3.8%) | 0 (95% interval 0 to 4.8%) |

The difference between the groups could be anything from 4.8 points lower to 3.8 points higher for agents. If a few percent of agent merges break, a sample of this size could miss it.

Agent pull requests were more often in the position where a break is possible, by 7.6 points (95% interval 4.0 to 11.3). Most of that comes from which repositories use agents. Compared inside the same repository the gap is 3.2 points, with an interval from -4.1 to 8.8, so it is not clear there is one.

![Share of merges that could break and that did break, agent and human](results/figure.png)

All tables, with the number of pull requests left after each step, are in [results/table.md](results/table.md).

## Run it

Python 3.12 and git 2.38 or newer.

```
python -m venv .venv
.venv/Scripts/activate          # Linux and macOS: source .venv/bin/activate
pip install -r requirements.txt
python report.py                # main table and figure from results/, a few seconds plus a 27 MB download
```

To redo the study from the start:

```
python study.py resolve         # clone 94 repositories without file contents, about 1 GB
python study.py analyze         # redo the merges and type check the sample
python control.py               # plant known breaks and see if they are caught, about 4 minutes
python report.py
python -m pytest
```

On a busy 12-thread laptop with under 2 GB of free memory, `analyze` took 75 minutes in two runs with 3 workers, and reused 38 of its 173 type checks from an earlier interrupted run. Cloning was done in several goes and not timed as a whole. One repository no longer exists. Every step saves its answers, so a stopped run continues where it left off.

## How it works

1. For each pull request, find the commit it produced, the target branch just before it, and the tip of the pull request.
2. Merge the two again with `git merge-tree`. All 1,660 merges gave exactly the files GitHub recorded, so the merges are the real ones.
3. Keep the merges where both sides changed Python. Otherwise the merged Python code equals one side's code and the merge cannot break it.
4. Draw at random at most 3 agent and 3 human merges per repository, so that one large project does not decide the result.
5. Run the Pyright type checker on the target branch, on the pull request, on the merged code and, if something looks new, on the point where they split. Count an error only if the merged code has more of it than the two sides explain. An error already on either side does not count, and neither does one that moved with a renamed file.
6. Compare the groups inside each repository, and in pairs of similar size and date.

A result of zero could also mean the checker sees nothing. As a control, `control.py` renames one imported function or class in the merged code of 30 repositories. The checker caught 29 of the 30.

The code of the studied projects is only read and type checked, never installed or run. `work/` holds copies of it, and `pytest.ini` keeps the test runner out of that folder.

## What this does not show

- These pull requests had all been merged, often after passing tests. A break found and fixed before merging is not in the data. The result is about what slips through, not about how often agents cause trouble on the way.
- A type checker finds missing names and wrong calls. It does not find code that runs and does the wrong thing. The control only covers missing names.
- The type-checked merges are a sample: 173 of the 284 that could break, limited to keep the run near an hour. Only changed files are checked. Early trial runs on 51 merges also covered unchanged files that import them and found nothing, but those runs are not in `results/`.
- Third-party packages are not installed, so errors about their types are missed.
- The merge commit could not be found for 206 of 1,866 pull requests.
- Close matching on date and size leaves only 19 pairs, too few to say anything alone.
- "Human" is the dataset's label. Some of those pull requests may have been written with AI help.
- Python only, in repositories that have both kinds of pull request.

## Related work

- Hao Li, Haoxiang Zhang, Ahmed E. Hassan. [AIDev: Studying AI Coding Agents on GitHub](https://arxiv.org/abs/2602.09185). The dataset used here.
- Daniel Ogenrwot, John Businge. [AgenticFlict: A Large-Scale Dataset of Merge Conflicts in AI Coding Agent Pull Requests on GitHub](https://arxiv.org/abs/2604.03551). Simulates merges of agent pull requests and reports a textual conflict rate of 27.67%.
- George Xu, Arjun Subramanian, Nithilan Karthik. [AI Agent Pull Requests on GitHub: Frequency, Structure, and Merge Conflict Rates](https://arxiv.org/abs/2607.04697). Textual conflicts between agent pull requests open at the same time.
- Bowen Shen, Cihan Xiao, Na Meng, Fei He. [Automatic Detection and Resolution of Software Merge Conflicts: Are We There Yet?](https://arxiv.org/abs/2102.11307) Textual, compiling and dynamic conflicts in 15 open-source projects.
- Galileu Santos de Jesus, Paulo Borba, Rodrigo Bonifácio, Matheus Barbosa de Oliveira. [Detecting Semantic Conflicts using Static Analysis](https://arxiv.org/abs/2310.04269). Behaviour changes that a type checker would not see.

These notes are based on the abstracts, not the full texts. Four web searches on merge conflicts and agent pull requests did not turn up a comparison of clean-merge breaks between agents and humans. That is a short search, and one may exist.

## Next question

Do breaks show up before merging? Taking each open pull request at the time it was opened, and merging it with the target branch as it moved on day by day, would include the cases that people or tests caught.
