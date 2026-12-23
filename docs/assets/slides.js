/* Course lecture template for reveal.js decks (see tools/build_slides.py).
 * Restructures every markdown slide into: header bar (first h2) / body / footer,
 * turns image slides into figures or two-column layouts, and shrinks overflowing slides. */
(function () {
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function isImagePara(n) {
    return n.tagName === 'P' && n.querySelector('img') &&
      n.textContent.trim() === '' ;
  }

  function figureFrom(p) {
    const fig = el('figure', 'acd-fig');
    p.querySelectorAll('img').forEach(img => {
      fig.appendChild(img);
    });
    const alt = fig.querySelector('img').getAttribute('alt') || '';
    // only descriptive alt texts become captions ("util sweep" is a file label, not a caption)
    if (alt && alt.trim().split(/\s+/).length >= 4) fig.appendChild(el('figcaption', null, alt));
    return fig;
  }

  function layout(section, idx, total, root) {
    if (section.classList.contains('acd-title')) return;
    const notes = Array.from(section.querySelectorAll(':scope > aside.notes'));
    notes.forEach(n => n.remove());
    const kids = Array.from(section.childNodes);
    const h2 = kids.find(n => n.nodeType === 1 && n.tagName === 'H2');

    const head = el('header', 'acd-head');
    const body = el('div', 'acd-body');
    if (h2) { head.appendChild(h2); }
    kids.forEach(n => { if (n !== h2) body.appendChild(n); });

    // drop empty text nodes for structure tests
    const blocks = Array.from(body.children);
    if (blocks.length === 0 && h2) {
      section.classList.add('acd-divider');
    }

    // figures: image-only paragraphs
    const imgParas = blocks.filter(isImagePara);
    imgParas.forEach(p => p.replaceWith(figureFrom(p)));
    const figs = Array.from(body.querySelectorAll(':scope > figure.acd-fig'));
    const others = Array.from(body.children).filter(n => !n.matches('figure.acd-fig'));
    if (figs.length === 1 && others.length > 0) {
      // two-column: text left, figure right (tables/code stay full width above/below)
      const wide = others.filter(n => n.matches('table, pre, .katex-display') ||
        n.querySelector(':scope > table, :scope > pre'));
      if (wide.length === 0) {
        const cols = el('div', 'acd-cols');
        const left = el('div', 'acd-col-text');
        others.forEach(n => left.appendChild(n));
        cols.appendChild(left);
        cols.appendChild(figs[0]);
        body.appendChild(cols);
        // wide plots (aspect > 1.7) read better stacked under the text than squeezed into a column
        const img = figs[0].querySelector('img');
        const decide = () => {
          if (img.naturalWidth / Math.max(1, img.naturalHeight) > 1.7) cols.classList.add('acd-stacked');
          delete body.dataset.fitted; fit(section);
        };
        if (img.complete && img.naturalWidth) decide(); else img.addEventListener('load', decide);
      }
    } else if (figs.length >= 1 && others.length === 0) {
      section.classList.add('acd-figslide');
      if (figs.length > 1) {
        const row = el('div', 'acd-figrow');
        figs.forEach(f => row.appendChild(f));
        body.appendChild(row);
      }
    }

    const foot = el('footer', 'acd-foot');
    foot.appendChild(el('span', 'acd-foot-l', root.dataset.acdCourse || ''));
    foot.appendChild(el('span', 'acd-foot-c', root.dataset.acdShort || ''));
    foot.appendChild(el('span', 'acd-foot-r', (idx + 1) + ' / ' + total));

    section.appendChild(head);
    section.appendChild(body);
    section.appendChild(foot);
    notes.forEach(n => section.appendChild(n));
  }

  function fit(section) {
    const body = section && section.querySelector(':scope > .acd-body');
    if (!body || body.dataset.fitted || body.clientHeight === 0) return;
    let scale = 1.0;
    body.style.fontSize = '';
    while (body.scrollHeight > body.clientHeight + 2 && scale > 0.62) {
      scale -= 0.04;
      body.style.fontSize = (scale * 100).toFixed(0) + '%';
    }
    body.dataset.fitted = '1';
  }

  function init() {
    const root = document.querySelector('.reveal');
    const sections = Array.from(document.querySelectorAll('.reveal .slides > section'));
    sections.forEach((s, i) => layout(s, i, sections.length, root));
    const printing = /print-pdf/gi.test(window.location.search);
    if (printing) {
      sections.forEach(fit);
    } else {
      fit(Reveal.getCurrentSlide());
      Reveal.on('slidechanged', e => fit(e.currentSlide));
    }
    Reveal.layout();
  }

  if (window.Reveal) {
    Reveal.on('ready', init);
  }
})();
