# Assessment

| Component | Weight | Notes |
|---|---|---|
| Weekly labs | 35% | 14 labs; lowest score dropped; due before the next lab session |
| Midterm milestone (W7) | 20% | [Manual atom-to-GDSII mini-flow](midterm.md) |
| Capstone proposal (W10) | 5% | 2 pages + baseline numbers |
| Final capstone (W14) | 30% | [Agentic multi-layer flow + verified PPA report](capstone.md) |
| Reading quizzes & participation | 10% | Short in-class quizzes on assigned readings |

## Lab grading (each lab, 10 points)

| Points | Criterion |
|---|---|
| 4 | **Reproducible results.** `run_all.sh` (or your modified version) runs from a fresh clone, and the reported numbers match your logs |
| 3 | **Analysis.** Answers to the tutorial's exercises, with units, plots and physical or engineering interpretation |
| 2 | **Extension.** At least one of the "Exercises / extensions" |
| 1 | **Hygiene.** Clear README, no hard-coded absolute paths, no large binaries committed |

Agent labs (Weeks 8–14) must also include:

- the JSONL trace of the run you report
- the success rate over at least 3 seeds
- a comparison against the provided non-LLM baseline

A lab whose agent fails but which analyzes the failure honestly can receive full marks. A lab that reports numbers absent from its trace receives zero for results.

## Late policy

Each student has 4 free late days for labs, to use in whole days. After that, late work loses 10% per day. The milestones (W7, W10, W14) can't use late days.
