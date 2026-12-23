# Slides

Lecture decks (16:9, reveal.js), one per week. Every deck follows the same template:

- a title slide
- a learning-objectives slide
- content slides with a header bar and a footer showing the course, week and slide number
- a closing slide that links this week's lab, the lecture notes and next week's topic

| Key | Action |
|---|---|
| ← → / space | navigate |
| `s` | speaker notes |
| `f` | fullscreen |
| `o` | overview |

**PDF handouts:** open a deck with `?print-pdf` after `.html` (for example `week06.html?print-pdf`), then print to PDF from Chrome or Edge, landscape, no margins.

!!! note "Editing slides"
    Slides are written in Markdown in `slides/weekNN.md`, and `python tools/build_slides.py` turns them into HTML. The template lives in three files:

    - `tools/build_slides.py`: title and closing slides, plus course metadata such as instructor and institution
    - `docs/assets/slides.css`: colors and layout
    - `docs/assets/slides.js`: header/footer, figure layout, auto-shrink

    A slide with text plus one image becomes a two-column layout automatically. A `> quote` becomes a "key idea" box.

| Week | Deck |
|---|---|
| 1 | [Atomic scale & materials physics (DFT)](week01.html) |
| 2 | [Device physics & TCAD](week02.html) |
| 3 | [Compact modeling & cell characterization](week03.html) |
| 4 | [Digital logic, RTL & verification](week04.html) |
| 5 | [Logic synthesis & static timing analysis](week05.html) |
| 6 | [Physical design & signoff (RTL→GDSII)](week06.html) |
| 7 | [System-level integration & DTCO](week07.html) |
| | **Part 2** |
| 8 | [Foundations of agentic EDA](week08.html) |
| 9 | [Agentic materials discovery & TCAD](week09.html) |
| 10 | [Agentic circuit sizing & macro closure](week10.html) |
| 11 | [Agentic front-end (spec → RTL → verification)](week11.html) |
| 12 | [Agentic synthesis, STA & physical closure](week12.html) |
| 13 | [Cross-stack DTCO & multi-agent systems](week13.html) |
| 14 | [Benchmarks, security & final capstone](week14.html) |
