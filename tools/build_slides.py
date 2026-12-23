#!/usr/bin/env python3
"""Build lecture slide decks (reveal.js) from Markdown with the course template.

    slides/weekNN.md  ->  docs/slides/weekNN.html

Authoring conventions (plain reveal.js markdown):
  * first line '# Week N — Title' (the title slide is generated from it + COURSE metadata)
  * '---' on its own line (blank lines around it) separates slides
  * every content slide starts with '## Slide title' -> rendered in the header bar
  * 'Note:' starts speaker notes (press 's' in the browser)
  * math: $...$ and $$...$$ (KaTeX); images relative to docs/slides/ (../assets/weekNN/x.png)
  * a slide whose body is only an image becomes a full-width figure (alt text = caption);
    a slide with text + one image becomes a two-column layout automatically
  * '> text' renders as a highlighted "key idea" box
  * '## Section title' with nothing else under it renders as a section-divider slide

The template adds, for every deck:
  * a title slide (course, week, part, instructor), an objectives slide if the deck has none,
    and a closing "wrap-up" slide (this week's lab + notes, next week, questions)
  * header bar, footer (course · week · slide n/N), left-aligned layout, auto-shrink on overflow
  * print to PDF: open the deck with ?print-pdf and print from the browser
"""
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "slides", ROOT / "docs" / "slides"
REVEAL = "https://cdn.jsdelivr.net/npm/reveal.js@5.1.0"
SITE = "https://dukehintsa.github.io/agentic-chip-design"

COURSE = {
    "title": "Agentic Chip Design: Atoms to Systems",
    "short": "Agentic Chip Design",
    "instructor": "Hintsa Fisseha Hishe",
    "institution": "Duke University",
}

# week: (short title, part, lab title)
WEEKS = {
    1: ("Atomic Scale & Materials Physics (DFT)", 1, "Si bands, gap and m* with PySCF"),
    2: ("Device Physics & TCAD", 1, "Poisson–Schrödinger, DEVSIM, nanosheet I–V"),
    3: ("Compact Modeling & Cell Characterization", 1, "VS-model fit, SKY130 ngspice, mini-Liberty"),
    4: ("Digital Logic, RTL & Verification", 1, "mac8 testbench, bug hunt, Yosys formal"),
    5: ("Logic Synthesis & Static Timing Analysis", 1, "Yosys + OpenSTA on SKY130"),
    6: ("Physical Design & Signoff (RTL → GDSII)", 1, "OpenROAD flow to GDS, DRC, LVS"),
    7: ("System-Level Integration & DTCO", 1, "Systolic-array DTCO model + midterm flow"),
    8: ("Foundations of Agentic EDA", 2, "Your first offline EDA agent"),
    9: ("Agentic Materials Discovery & TCAD", 2, "BO vs LLM agent for device and extraction loops"),
    10: ("Agentic Circuit Sizing & Macro Closure", 2, "Multi-agent SRAM sizing under variability"),
    11: ("Agentic Front-End: Spec → RTL → Verification", 2, "Spec→RTL self-debugging agent"),
    12: ("Agentic Synthesis, STA & Physical Closure", 2, "PPA closure agent on the OpenROAD flow"),
    13: ("Cross-Stack DTCO & Multi-Agent Systems", 2, "Hierarchical multi-agent DTCO"),
    14: ("Benchmarks, Security & Final Capstone", 2, "Benchmarking and red-teaming agents"),
}
PARTS = {1: "Part 1 · Physics to silicon, by hand", 2: "Part 2 · Agentic semiconductor design"}

# Condensed objectives for decks that do not have their own objectives slide.
OBJECTIVES = {
    1: ["State the many-body problem and the Kohn–Sham construction",
        "Explain why LDA/PBE underestimate band gaps, and how HSE/GW fix it",
        "Control the numerics: basis, pseudopotentials, k-points, SCF convergence",
        "Extract an indirect gap and effective masses from a band structure",
        "Pass $E_g$, $m^*$, $\\varepsilon$, $\\chi$ upward to TCAD, with uncertainty labels"],
    2: ["Derive drift–diffusion from the Boltzmann transport equation, and know when it breaks",
        "Estimate on-current with the ballistic / virtual-source picture",
        "Compute confinement and scale-length effects in FinFET, GAA and CFET",
        "Quantify $V_t$, SS, DIBL, $I_{on}/I_{off}$, $C_{gg}$, traps and variability",
        "Choose between full TCAD and a quasi-2-D compact-physics model"],
    3: ["Explain why circuit simulation needs compact models, and the three model families",
        "Write the virtual-source current equation; describe BSIM-CMG's structure",
        "Plan a staged parameter extraction with the right fitting objective",
        "Simulate inverter VTC, NAND2, FO4 delay and 6T-SRAM noise margins in SPICE",
        "Build and judge a small NLDM Liberty table across PVT corners"],
    6: ["Walk the physical-design flow: floorplan → PDN → place → CTS → route → signoff",
        "Size a floorplan from cell area, utilisation and aspect ratio",
        "Explain analytic global placement, legalisation and clock-tree goals",
        "Tell router-clean from DRC-clean; run extraction, post-route STA, DRC, LVS",
        "Read the reports an agent will later have to act on"],
    9: ["Design a DFT-in-the-loop screening funnel with fidelity tiers",
        "Fit a Gaussian-process surrogate and interpret its kernel",
        "Derive expected improvement; extend BO to batches, constraints, fidelities",
        "Build an error-bounded compact-model extraction loop",
        "Decide what belongs to BO, to scripts and to an LLM agent, using measurements"],
    10: ["Pose transistor sizing as constrained optimisation",
         "Analyse 6T SRAM read, write and hold stability and assist schemes",
         "Relate failure probability, array size and yield (why 6σ matters)",
         "Derive mean-shift importance sampling and find the most probable failure point",
         "Build a guarded multi-agent sizing loop and compare it fairly with BO"],
}

TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<link rel="stylesheet" href="{reveal}/dist/reset.css">
<link rel="stylesheet" href="{reveal}/dist/reveal.css">
<link rel="stylesheet" href="{reveal}/dist/theme/white.css">
<link rel="stylesheet" href="{reveal}/plugin/highlight/github.css">
<link rel="stylesheet" href="../assets/slides.css">
</head>
<body>
<div class="reveal" data-acd-week="{week}" data-acd-course="{course}" data-acd-short="{short}"><div class="slides">
<section data-markdown data-separator="^\\n---\\n" data-separator-vertical="^\\n--\\n" data-separator-notes="^Note:">
<textarea data-template>
{body}
</textarea>
</section>
</div></div>
<script src="{reveal}/dist/reveal.js"></script>
<script src="{reveal}/plugin/markdown/markdown.js"></script>
<script src="{reveal}/plugin/highlight/highlight.js"></script>
<script src="{reveal}/plugin/notes/notes.js"></script>
<script src="{reveal}/plugin/math/math.js"></script>
<script src="../assets/slides.js"></script>
<script>
Reveal.initialize({{hash: true, width: 1280, height: 720, margin: 0, center: false,
  controls: true, controlsTutorial: false, progress: true, slideNumber: false, transition: 'fade',
  transitionSpeed: 'fast', pdfSeparateFragments: false,
  plugins: [RevealMarkdown, RevealHighlight, RevealNotes, RevealMath.KaTeX]}});
</script>
</body>
</html>
"""

SEP = re.compile(r"\n---\n")


def split_slides(text: str) -> list[str]:
    return [s.strip("\n") for s in SEP.split("\n" + text.strip("\n") + "\n")]


def split_note(slide: str) -> tuple[str, str]:
    m = re.search(r"^Note:", slide, flags=re.M)
    return (slide[:m.start()].rstrip(), slide[m.start():]) if m else (slide, "")


def title_slide(week: int, deck_title: str, note: str) -> str:
    short, part, _ = WEEKS.get(week, (deck_title, 1, ""))
    main, sub = (short.split(" (", 1) + [""])[:2]
    if not sub and ":" in main:
        main, sub = main.split(":", 1)
    sub = sub.rstrip(")").strip()
    meta = " · ".join(x for x in (COURSE["instructor"], COURSE["institution"]) if x)
    return "\n".join([
        '<!-- .slide: class="acd-title" -->',
        f'<div class="ts-course">{html.escape(COURSE["title"])}</div>',
        f'<div class="ts-week">Week {week}</div>',
        f'<h1>{html.escape(main.strip())}</h1>',
        f'<div class="ts-sub">{html.escape(sub)}</div>' if sub else "",
        f'<div class="ts-part">{html.escape(PARTS[part])}</div>',
        f'<div class="ts-meta">{html.escape(meta)}</div>',
        "", note]).strip("\n")


def objectives_slide(week: int) -> str:
    items = "\n".join(f"- {o}" for o in OBJECTIVES[week])
    return f"## Learning objectives\n\nBy the end of this week you should be able to:\n\n{items}"


def closing_slide(week: int) -> str:
    short, part, lab = WEEKS[week]
    nxt = WEEKS.get(week + 1)
    nn = f"{week:02d}"
    lines = [
        '<!-- .slide: class="acd-closing" -->',
        "## Wrap-up",
        "",
        '<div class="wrap-grid">',
        f'<div class="wrap-card"><div class="wrap-k">Lab {week}</div>'
        f'<div class="wrap-v"><a href="../tutorials/week{nn}/">{html.escape(lab)}</a></div>'
        f'<div class="wrap-s"><code>bash labs/week{nn}/run_all.sh</code></div></div>',
        f'<div class="wrap-card"><div class="wrap-k">Read</div>'
        f'<div class="wrap-v"><a href="../lectures/week{nn}/">Lecture notes, Week {week}</a></div>'
        f'<div class="wrap-s">review questions at the end</div></div>',
    ]
    if nxt:
        lines.append(f'<div class="wrap-card"><div class="wrap-k">Next week</div>'
                     f'<div class="wrap-v">Week {week + 1}: {html.escape(nxt[0])}</div>'
                     f'<div class="wrap-s">{html.escape(PARTS[nxt[1]]) if nxt[1] != part else "&nbsp;"}</div></div>')
    else:
        lines.append('<div class="wrap-card"><div class="wrap-k">Next</div>'
                     '<div class="wrap-v"><a href="../capstone/">Capstone demos</a></div>'
                     '<div class="wrap-s">offline, verified PPA report</div></div>')
    lines += ["</div>", "", '<div class="wrap-q">Questions?</div>']
    return "\n".join(lines)


def build(src: Path) -> Path:
    text = src.read_text(encoding="utf-8")
    m = re.search(r"^#\s+(.+)$", text, flags=re.M)
    deck_title = m.group(1).strip() if m else src.stem
    wm = re.search(r"(\d+)", src.stem)
    week = int(wm.group(1)) if wm else 0
    slides = split_slides(text)

    if week in WEEKS:
        _, note = split_note(slides[0])
        slides[0] = title_slide(week, deck_title, note)
        has_obj = any(re.match(r"^##\s+(learning objectives|objectives|today)\b", s, flags=re.I | re.M)
                      for s in slides[1:3])
        if not has_obj and week in OBJECTIVES:
            slides.insert(1, objectives_slide(week))
        slides.append(closing_slide(week))
        full = f"Week {week} · {WEEKS[week][0]}"
    else:
        full = deck_title

    body = "\n\n---\n\n".join(slides).replace("</textarea>", "&lt;/textarea&gt;")
    out = OUT / (src.stem + ".html")
    out.write_text(TEMPLATE.format(title=html.escape(full), reveal=REVEAL, body=body, week=week,
                                   course=html.escape(COURSE["title"]),
                                   short=html.escape(f"Week {week} · {WEEKS[week][0]}" if week in WEEKS
                                                     else deck_title)),
                   encoding="utf-8")
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    srcs = sorted(SRC.glob("*.md")) if len(sys.argv) == 1 else [Path(a) for a in sys.argv[1:]]
    for s in srcs:
        print("built", build(s).relative_to(ROOT))


if __name__ == "__main__":
    main()
