#!/usr/bin/env python3
"""Build reveal.js slide decks from Markdown.

    slides/weekNN.md  ->  docs/slides/weekNN.html

Markdown conventions (reveal.js markdown plugin):
  * first line '# Title' is used as the deck title
  * '---' on its own line separates slides, '--' separates vertical sub-slides
  * 'Note:' starts speaker notes (press 's' in the browser)
  * math: $...$ inline and $$...$$ display (KaTeX)
  * images: relative to docs/slides/ (put them in docs/assets/)
"""
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "slides", ROOT / "docs" / "slides"
REVEAL = "https://cdn.jsdelivr.net/npm/reveal.js@5.1.0"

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
<div class="reveal"><div class="slides">
<section data-markdown data-separator="^\\n---\\n" data-separator-vertical="^\\n--\\n" data-separator-notes="^Note:">
<textarea data-template>
{body}
</textarea>
</section>
</div></div>
<div class="acd-footer"><a href="../">&#8962; Course site</a> &middot; {short}</div>
<script src="{reveal}/dist/reveal.js"></script>
<script src="{reveal}/plugin/markdown/markdown.js"></script>
<script src="{reveal}/plugin/highlight/highlight.js"></script>
<script src="{reveal}/plugin/notes/notes.js"></script>
<script src="{reveal}/plugin/math/math.js"></script>
<script>
Reveal.initialize({{hash: true, slideNumber: 'c/t', width: 1280, height: 760, margin: 0.06,
  plugins: [RevealMarkdown, RevealHighlight, RevealNotes, RevealMath.KaTeX]}});
</script>
</body>
</html>
"""


def build(src: Path) -> Path:
    text = src.read_text(encoding="utf-8")
    m = re.search(r"^#\s+(.+)$", text, flags=re.M)
    title = m.group(1).strip() if m else src.stem
    # the only thing that can break a <textarea> is a literal closing tag
    body = text.replace("</textarea>", "&lt;/textarea&gt;")
    out = OUT / (src.stem + ".html")
    out.write_text(TEMPLATE.format(title=html.escape(title), reveal=REVEAL, body=body,
                                   short=html.escape(title)), encoding="utf-8")
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    srcs = sorted(SRC.glob("*.md")) if len(sys.argv) == 1 else [Path(a) for a in sys.argv[1:]]
    for s in srcs:
        print("built", build(s).relative_to(ROOT))


if __name__ == "__main__":
    main()
