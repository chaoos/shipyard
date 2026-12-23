// Text in a PDF's own fonts (the standard 14: nothing embedded): Helvetica and its bold in WinAnsi, Symbol for Greek and
// mathematics; its width, so that it sits where the SVG has it. Pure: no imports, no DOM.
const fontWidths = t => t.split(' ').flatMap(x => { const [w, n] = x.split('*').map(Number); return Array(n || 1).fill(w); });  // (of the characters 32–255, in 1/1000 of the size: Adobe's metrics)
const FONT_W = {
  F1: fontWidths('278*2 355 556*2 889 667 191 333*2 389 584 278 333 278*2 556*10 278*2 584*3 556 1015 667*2 722*2 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 944 667*2 611 278*3 469 556 333 556*2 500 556*2 278 556*2 222*2 500 222 833 556*4 333 500 278 556 500 722 500*3 334 260 334 584 0 556 0 222 556 333 1000 556*2 333 1000 667 333 1000 0 611 0*2 222*2 333*2 350 556 1000 333 1000 500 333 944 0 500 667 278 333 556*4 260 556 333 737 370 556 584 333 737 333 400 584 333*3 556 537 278 333*2 365 556 834*3 611 667*6 1000 722 667*4 278*4 722*2 778*5 584 778 722*4 667*2 611 556*6 889 500 556*4 278*4 556*7 584 611 556*4 500 556 500'),
  F2: fontWidths('278 333 474 556*2 889 722 238 333*2 389 584 278 333 278*2 556*10 333*2 584*3 611 975 722*4 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611 722 667 944 667*2 611 333 278 333 584 556 333 556 611 556 611 556 333 611*2 278*2 556 278 889 611*4 389 556 333 611 556 778 556*2 500 389 280 389 584 0 556 0 278 556 500 1000 556*2 333 1000 667 333 1000 0 611 0*2 278*2 500*2 350 556 1000 333 1000 556 333 944 0 500 667 278 333 556*4 280 556 333 737 370 556 584 333 737 333 400 584 333*3 611 556 278 333*2 365 556 834*3 611 722*6 1000 722 667*4 278*4 722*2 778*5 584 778 722*4 667*2 611 556*6 889 556*5 278*4 611*7 584 611*5 556 611 556')};
// WinAnsi's 128–159 (the others of 32–255 are Unicode's own)
const FONT_WIN = new Map([...'€ ‚ƒ„…†‡ˆ‰Š‹Œ Ž  ‘’“”•–—˜™š›œ žŸ'].map((c, i) => [c, 128 + i]).filter(([c]) => c !== ' '));
// Symbol's: character, its code (hex), its width
const FONT_SYM = new Map('∀22:713 ∃24:549 ∋27:439 −2d:549 ≅40:549 Α41:722 Β42:667 Χ43:722 Δ44:612 Ε45:611 Φ46:763 Γ47:603 Η48:722 Ι49:333 ϑ4a:631 Κ4b:722 Λ4c:686 Μ4d:889 Ν4e:722 Ο4f:722 Π50:768 Θ51:741 Ρ52:556 Σ53:592 Τ54:611 Υ55:690 ς56:439 Ω57:768 Ξ58:645 Ψ59:795 Ζ5a:611 ∴5c:863 ⊥5e:658 α61:631 β62:549 χ63:549 δ64:494 ε65:439 φ66:521 γ67:411 η68:603 ι69:329 ϕ6a:603 κ6b:549 λ6c:549 μ6d:576 ν6e:521 ο6f:549 π70:549 θ71:521 ρ72:549 σ73:603 τ74:439 υ75:576 ϖ76:713 ω77:686 ξ78:493 ψ79:686 ζ7a:494 ∼7e:549 ′a2:247 ≤a3:549 ∞a5:713 ↔ab:1042 ←ac:987 ↑ad:603 →ae:987 ↓af:603 ″b2:411 ≥b3:549 ∝b5:713 ∂b6:494 ≠b9:549 ≡ba:549 ≈bb:549 ℵc0:823 ℑc1:686 ℜc2:795 ⊗c4:768 ⊕c5:768 ∅c6:823 ∩c7:768 ∪c8:768 ⊃c9:713 ⊇ca:713 ⊄cb:713 ⊂cc:713 ⊆cd:713 ∈ce:713 ∉cf:713 ∠d0:768 ∇d1:713 ∏d5:823 √d6:549 ⋅d7:250 ∧d9:603 ∨da:603 ⇔db:1042 ⇐dc:987 ⇑dd:603 ⇒de:987 ⇓df:603 ◊e0:494 ⟨e1:329 ∑e5:713 ⟩f1:329 ∫f2:274'
  .split(' ').map(x => { const c = [...x][0], [h, w] = x.slice(c.length).split(':'); return [c, [parseInt(h, 16), +w]]; }));
// what looks the same in the fonts there are
const FONT_LIKE = {'‐': '-', '‑': '-', '‒': '–', '―': '—', '⁄': '/', '∕': '/', '∗': '*', '∙': '·', '⟶': '→', '⟵': '←', '≪': '«', '≫': '»', '∆': 'Δ', '\u200b': '', '\u200d': '', '\ufe0f': '', '\t': ' ', '\n': ' '};
const FONT_SUP = /[²³¹ʰ-ʸᴬ-ᵡ⁰-ⁿ]/, FONT_SUB = /[ᵢ-ᵪ₀-ₜ]/;
// one character: [[font, code, width]]; [] nothing; null: in none of the fonts
function fontGlyph(c, f) {
  const u = c.codePointAt(0), code = u >= 32 && u < 127 || u >= 160 && u < 256 ? u : FONT_WIN.get(c);
  if (code) return [[f, code, FONT_W[f][code - 32]]];
  if (FONT_SYM.has(c)) return [['F3', ...FONT_SYM.get(c)]];
  if (c in FONT_LIKE) return FONT_LIKE[c] ? fontGlyph(FONT_LIKE[c], f) : [];
  if (/\p{Zs}/u.test(c)) return fontGlyph(' ', f);
  const d = [...c.normalize('NFKD').replace(/\p{M}/gu, '')];  // (ő: o; ﬁ: fi; ℓ: l)
  if (!d.length || d.join('') === c) return null;
  const gs = d.map(x => fontGlyph(x, f));
  return gs.includes(null) ? null : gs.flat();
}
// a text as pieces of one font: {runs: [{font, codes, w (of 1000), k (its size, of the text's), rise (of the text's size)}],
// w, odd: [the characters none of the fonts has: ?]}
export function textRuns(text, bold = false) {
  const f = bold ? 'F2' : 'F1', runs = [], odd = [];
  for (const c of String(text)) {
    const k = FONT_SUP.test(c) || FONT_SUB.test(c) ? .66 : 1, rise = FONT_SUP.test(c) ? .36 : FONT_SUB.test(c) ? -.14 : 0;
    let gs = fontGlyph(k < 1 ? c.normalize('NFKD') : c, f);
    if (!gs) { odd.push(c); gs = fontGlyph('?', f); }
    for (const [font, code, w] of gs) {
      const r = runs[runs.length - 1];
      if (r && r.font === font && r.rise === rise) { r.codes.push(code); r.w += w; } else runs.push({font, codes: [code], w, k, rise});
    }
  }
  return {runs, w: runs.reduce((a, r) => a + r.w * r.k, 0), odd};
}
export const textWidth = (text, size, bold = false) => textRuns(text, bold).w * size / 1000;
