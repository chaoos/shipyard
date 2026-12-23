// A PDF of the figures as the page draws them (svg.js): vector, the text as text. Each figure a page of its size. It knows
// what those SVGs are made of (rect, line, path, circle, text, g, a clipPath, an svg in an svg), nothing else: an error. Pure.
import {textRuns} from './pdffont.js';
const pdfNum = v => String(+(+v).toFixed(3)), PDF_PT = .75;  // (a pixel: 0.75 pt)
const pdfRgb = c => { const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(c); if (!m) throw new Error(`${c}: no colour a PDF can have`); return m.slice(1).map(x => pdfNum(parseInt(x, 16) / 255)).join(' '); };
const pdfPlain = t => t.replace(/&(amp|lt|gt|quot|#39);/g, (m, e) => ({amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'"}[e]));
const PDF_K = .5523;  // (a quarter of a circle as a curve)
function pdfCorner(x, y, w, h, r) {  // (a rectangle with round corners; a circle: r half of both)
  const c = (...v) => v.map(pdfNum).join(' ') + ' c', k = r * (1 - PDF_K);
  return [`${pdfNum(x + r)} ${pdfNum(y)} m ${pdfNum(x + w - r)} ${pdfNum(y)} l`, c(x + w - k, y, x + w, y + k, x + w, y + r), `${pdfNum(x + w)} ${pdfNum(y + h - r)} l`, c(x + w, y + h - k, x + w - k, y + h, x + w - r, y + h),
    `${pdfNum(x + r)} ${pdfNum(y + h)} l`, c(x + k, y + h, x, y + h - k, x, y + h - r), `${pdfNum(x)} ${pdfNum(y + r)} l`, c(x, y + k, x + k, y, x + r, y), 'h'].join(' ');
}
function pdfPath(d) {  // (M L H V Z and h v l: what the plots use)
  const out = []; let x = 0, y = 0;
  for (const [, c, a] of d.matchAll(/([a-zA-Z])([^a-zA-Z]*)/g)) {
    const v = (a.match(/-?\d*\.?\d+(?:e[-+]?\d+)?/g) || []).map(Number);
    if (c === 'Z' || c === 'z') { out.push('h'); continue; }
    const two = 'MLl'.includes(c);
    if (!two && !'HVhv'.includes(c) || !v.length || two && v.length % 2) throw new Error(`path ${c}: not known`);
    for (let i = 0; i < v.length; i += two ? 2 : 1) {
      if (c === 'l') { x += v[i]; y += v[i + 1]; } else if (two) { x = v[i]; y = v[i + 1]; }
      else if (c === 'H') x = v[i]; else if (c === 'V') y = v[i]; else if (c === 'h') x += v[i]; else y += v[i];
      out.push(`${pdfNum(x)} ${pdfNum(y)} ${c === 'M' && !i ? 'm' : 'l'}`);
    }
  }
  return out.join(' ');
}
// the drawing operators of an SVG; gs: {opacities used: its name}, odd: the characters no font has
function pdfDraw(svg, gs, odd) {
  const out = [], clips = {}, stack = [];
  let text = null, clip = null;
  const alpha = (fill, line) => { const k = `${fill} ${line}`; if (k !== '1 1') out.push(`/${gs[k] = gs[k] || 'G' + Object.keys(gs).length} gs`); };
  const shape = (a, ops, open = false) => {
    const fill = a.fill === undefined ? (open ? 'none' : '#000000') : a.fill, line = a.stroke || 'none', o = +(a.opacity ?? 1);
    if (fill === 'none' && line === 'none') return;
    out.push('q'); alpha(o * (a['fill-opacity'] ?? 1), o);
    if (fill !== 'none') out.push(pdfRgb(fill) + ' rg');
    if (line !== 'none') {
      out.push(`${pdfRgb(line)} RG ${pdfNum(a['stroke-width'] ?? 1)} w`);
      if (a['stroke-dasharray']) out.push(`[${a['stroke-dasharray']}] 0 d`);
      if (a['stroke-linecap'] === 'round') out.push('1 J');
      if (a['stroke-linejoin'] === 'round') out.push('1 j');
    }
    out.push(ops, fill === 'none' ? 'S' : line === 'none' ? 'f' : 'B', 'Q');
  };
  for (const [, end, tag, attrs, one, chars] of svg.matchAll(/<(\/?)([\w]+)((?:\s+[\w:-]+="[^"]*")*)\s*(\/?)>|([^<]+)/g)) {
    if (chars !== undefined) { if (text) text.s += pdfPlain(chars); continue; }
    const a = Object.fromEntries([...(attrs || '').matchAll(/([\w:-]+)="([^"]*)"/g)].map(m => [m[1], pdfPlain(m[2])]));
    if (!end && /="[^"]*(NaN|Infinity)/.test(attrs || '')) continue;  // (what has no place: not drawn, as in the SVG)
    if (end) {
      if (tag === 'text') { if (text) writeText(text); text = null; } else if (tag === 'clipPath') clip = null; else if (stack.pop()) out.push('Q');
      continue;
    }
    if (tag === 'svg') { out.push('q', `1 0 0 1 ${pdfNum(a.x || 0)} ${pdfNum(a.y || 0)} cm 0 0 ${pdfNum(a.width)} ${pdfNum(a.height)} re W n`); stack.push(true); }
    else if (tag === 'g') { const id = /^url\(#(.+)\)$/.exec(a['clip-path'] || ''); if (id) out.push('q', clips[id[1]] + ' W n'); stack.push(!!id); }
    else if (tag === 'clipPath') clip = a.id;
    else if (tag === 'rect') {
      const v = [a.x || 0, a.y || 0, a.width, a.height].map(Number), box = v.map(pdfNum).join(' ') + ' re';
      if (clip) clips[clip] = box; else shape(a, +a.rx ? pdfCorner(...v, +a.rx) : box);
    }
    else if (tag === 'circle') shape(a, pdfCorner(a.cx - a.r, a.cy - a.r, 2 * a.r, 2 * a.r, +a.r));
    else if (tag === 'line') shape(a, `${pdfNum(a.x1)} ${pdfNum(a.y1)} m ${pdfNum(a.x2)} ${pdfNum(a.y2)} l`, true);
    else if (tag === 'path') shape(a, pdfPath(a.d), true);
    else if (tag === 'text') text = {a, s: ''};
    else throw new Error(`<${tag}>: not known`);
    if (one && (tag === 'svg' || tag === 'g') && stack.pop()) out.push('Q');
  }
  function writeText({a, s}) {
    const size = +a['font-size'], t = textRuns(s, +a['font-weight'] >= 600), w = t.w * size / 1000;
    const tr = /^(?:translate\(([-\d.]+) ([-\d.]+)\))?\s*(?:rotate\(([-\d.]+)\))?$/.exec(a.transform || '');
    if (!tr) throw new Error(`transform ${a.transform}: not known`);
    odd.push(...t.odd);
    const r = (tr[3] || 0) * Math.PI / 180, c = Math.cos(r), si = Math.sin(r), x = +(a.x || 0) - (a['text-anchor'] === 'middle' ? w / 2 : a['text-anchor'] === 'end' ? w : 0), y = +(a.y || 0);
    const X = +(tr[1] || 0) + x * c - y * si, Y = +(tr[2] || 0) + x * si + y * c;
    out.push('BT', pdfRgb(a.fill || '#000000') + ' rg', `${[c, si, si, -c, X, Y].map(pdfNum).join(' ')} Tm`);  // (y goes down in the SVG: each letter turned back)
    for (const q of t.runs) out.push(`/${q.font} ${pdfNum(size * q.k)} Tf ${pdfNum(size * q.rise)} Ts <${q.codes.map(b => b.toString(16).padStart(2, '0')).join('')}> Tj`);
    out.push('ET');
  }
  return out.join('\n');
}
// figs: [{svg, W, H}], each a page; title: the document's. {bytes (Uint8Array), odd: [the characters shown as ?]}
export function pdfOf(figs, title) {
  const gs = {}, odd = [], objs = [], add = s => objs.push(s);  // (its number)
  const pages = figs.map(f => ({...f, ops: `${PDF_PT} 0 0 -${PDF_PT} 0 ${pdfNum(f.H * PDF_PT)} cm\n4 M\n${pdfDraw(f.svg, gs, odd)}`}));
  const utf16 = t => '<FEFF' + [...Array(t.length).keys()].map(i => t.charCodeAt(i).toString(16).padStart(4, '0')).join('') + '>';
  add('<< /Type /Catalog /Pages 2 0 R >>');
  add(`<< /Type /Pages /Count ${pages.length} /Kids [${pages.map((_, i) => `${8 + 2 * i} 0 R`).join(' ')}] >>`);
  add(`<< /Title ${utf16(title)} /Producer (shipyard) >>`);
  const font = (b, enc = '') => add(`<< /Type /Font /Subtype /Type1 /BaseFont /${b}${enc} >>`), win = ' /Encoding /WinAnsiEncoding';
  font('Helvetica', win); font('Helvetica-Bold', win); font('Symbol');
  add(`<< /Font << /F1 4 0 R /F2 5 0 R /F3 6 0 R >> /ExtGState << ${Object.entries(gs).map(([k, v]) => `/${v} << /ca ${k.split(' ')[0]} /CA ${k.split(' ')[1]} >>`).join(' ')} >> >>`);
  for (const p of pages) {
    add(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pdfNum(p.W * PDF_PT)} ${pdfNum(p.H * PDF_PT)}] /Resources 7 0 R /Contents ${objs.length + 2} 0 R >>`);
    add(`<< /Length ${p.ops.length} >>\nstream\n${p.ops}\nendstream`);
  }
  let s = '%PDF-1.4\n%âãÏÓ\n';
  const at = objs.map((o, i) => { const x = s.length; s += `${i + 1} 0 obj\n${o}\nendobj\n`; return x; }), xref = s.length;
  s += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${at.map(x => String(x).padStart(10, '0') + ' 00000 n \n').join('')}trailer\n<< /Size ${objs.length + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return {bytes: Uint8Array.from(s, c => c.charCodeAt(0)), odd: [...new Set(odd)]};
}
