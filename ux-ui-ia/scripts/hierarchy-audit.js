// ux-ui-ia hierarchy audit: measures the visual hierarchy of the rendered viewport.
// Run the whole file as an expression in the page (Playwright page.evaluate, a browser
// console, an MCP evaluate tool). It reads the page, changes nothing, and returns JSON:
//   flags    what breaks the hierarchy, with numbers
//   loudest  text and solid buttons, most prominent first (a size x weight x contrast heuristic)
//   styles   how many sizes, weights and neutral text colors are in view
// Compare `loudest` with your ranked content list. Scroll and run again for each screenful.
(() => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const paint = (colors) => { // composite any CSS colors, oklch and alpha included, to one sRGB pixel
    cx.fillStyle = '#fff'; cx.fillRect(0, 0, 1, 1);
    for (const c of colors) { cx.fillStyle = c; cx.fillRect(0, 0, 1, 1); }
    return [...cx.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const lum = (p) => { const [r, g, b] = p.map(v => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const opaque = (c) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = c; cx.fillRect(0, 0, 1, 1); return cx.getImageData(0, 0, 1, 1).data[3] === 255; };
  const painted = (s) => s.backgroundImage !== 'none' && !s.backgroundSize.split(',')[0].trim().split(' ').some(v => /^[\d.]+(px|%)$/.test(v) && parseFloat(v) <= 4); // a hairline is an underline, not a fill
  const layers = (el) => { // background colors from the nearest opaque one down; null when an image shows through
    const out = [];
    for (let e = el; e; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (painted(s) && s.backgroundImage.includes('url(')) return null;
      const stop = painted(s) && s.backgroundImage.match(/(?:rgba?|hsla?|oklch|oklab|lch|lab|color)\([^)]*\)/); // a gradient counts as its first color
      if (stop) out.unshift(stop[0]);
      out.unshift(s.backgroundColor);
      if (opaque(s.backgroundColor) || (stop && opaque(stop[0]))) break;
    }
    return out;
  };
  const chroma = (p) => Math.max(...p) - Math.min(...p);
  const seen = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom <= 0 || r.right <= 0 || r.top >= innerHeight || r.left >= innerWidth) return false;
    return el.checkVisibility ? el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) : true;
  };
  const modal = [...document.querySelectorAll('dialog:modal, [aria-modal="true"]')].filter(seen).pop(); // closed modals often stay in the page
  const scope = modal || document.body;
  const short = (t) => t.replace(/\s+/g, ' ').trim().slice(0, 60);
  const ACTION = 'button, a, [role="button"], input[type="submit"]';
  const STATE = '[role="tab"], [role="switch"], [role="checkbox"], [role="radio"], [aria-current], [aria-pressed], [aria-selected]';

  const weak = [];
  const solids = [...scope.querySelectorAll(ACTION)].filter(b => !b.matches(STATE) && !b.disabled && seen(b)).filter(b => {
    const r = b.getBoundingClientRect(), under = layers(b.parentElement);
    if (r.width < 56 || r.height < 24 || r.height > 80) return false; // icon buttons and cards
    const s = getComputedStyle(b);
    if (painted(s) && (!under || s.backgroundImage.includes('url('))) return true;
    if (!under) return opaque(s.backgroundColor);
    const fill = paint(layers(b)), c = ratio(fill, paint(under));
    if (c < 2.95 && c >= 1.3 && chroma(fill) >= 96) weak.push(`"${short(b.innerText || b.value || '')}" ${c.toFixed(1)}:1`);
    return c >= 3 || (c >= 1.3 && chroma(fill) >= 96);
  });

  const texts = new Map(); // one record per element that owns text
  const walk = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const el = n.parentElement, t = n.data.trim();
    if (!t || !/[\p{L}\p{N}]/u.test(t) || el.closest('script, style, noscript, svg, option, video, audio, canvas') || !seen(el)) continue;
    if (texts.has(el)) { texts.get(el).text += ' ' + t; continue; }
    const s = getComputedStyle(el), under = layers(el), rgb = under && paint([...under, s.color]);
    const size = parseFloat(s.fontSize), weight = +s.fontWeight;
    const contrast = rgb ? ratio(rgb, paint(under)) : null;
    const neutral = rgb ? chroma(rgb) < 48 : false;
    texts.set(el, { text: t, size, weight, contrast, neutral, rgb, action: !!el.closest(ACTION + ', input, select, textarea, label, [role="tab"]') });
  }
  const all = [...texts.values()], chars = (l) => l.reduce((n, t) => n + t.text.length, 0), total = chars(all) || 1;
  const body = all.filter(t => !t.action), plain = body.filter(t => t.neutral);
  const uniq = (l) => [...new Set(l)];
  const sizes = uniq(all.map(t => t.size)).sort((a, b) => b - a), weights = uniq(all.map(t => t.weight)).sort();
  const colors = uniq(plain.map(t => t.rgb.join())), tones = uniq(plain.map(t => Math.round(Math.log2(t.contrast) * 2)));

  const flags = [], flag = (id, detail) => flags.push({ id, detail });
  if (solids.length > 1) flag('competing-primaries', `${solids.length} solid buttons in view: ${solids.map(b => short(b.innerText || b.value || '')).join(' | ')}. Keep one; make the others outline or text.`);
  if (!all.length) flag('nothing-measured', 'No text in view, so this is not a pass. Wait for the page to load, or run inside the frame that holds the content.');
  const fields = [...scope.querySelectorAll('input, select, textarea')].filter(f => !/^(hidden|submit|button|reset|image)$/.test(f.type) && seen(f)).length;
  const codes = new Set(Intl.supportedValuesOf?.('currency') ?? ['USD', 'EUR', 'GBP']);
  const isValue = (t) => { // starts with a number, a sign or a currency: "$4,200", "EUR 49", "12 days"; not "June 2024" or "100 days of code"
    const rest = codes.has(t.slice(0, 3)) ? t.slice(3) : t;
    return /^\P{L}*\p{N}/u.test(rest) && (rest.match(/\p{L}/gu) || []).length <= 5;
  };
  const big = all.filter(t => !isValue(t.text)).reduce((m, t) => (t.size > (m?.size ?? 0) ? t : m), null); // a big number is a value, not a title; markup can't tell, many titles are plain divs
  if (fields >= 3 && big?.size >= 48 && innerWidth >= 768) flag('title-over-task', `"${short(big.text)}" is ${big.size}px above ${fields} fields. On a working screen the first step leads: keep the title under about 40px.`);
  if (weak.length) flag('weak-primary', `Solid button close to its background: ${weak.join(', ')}. Aim for 3:1.`);
  if (body.length >= 8 && tones.length < 2) flag('no-quiet-text', 'All neutral text has about the same contrast. Give support text and metadata a lighter tone (4.5:1 or more).');
  const bold = chars(body.filter(t => t.weight >= 580)) / (chars(body) || 1);
  if (body.length >= 8 && bold > 0.4) flag('too-much-bold', `${Math.round(bold * 100)}% of the text outside controls is 600 or heavier. Keep bold for titles and key values.`);
  const w = body.map(t => t.weight), z = body.map(t => t.size);
  if (body.length >= 8 && Math.max(...w) - Math.min(...w) < 150 && Math.max(...z) < 2 * Math.min(...z)) flag('one-weight', 'Titles and support text do not differ in weight. Use 600 for titles, 400 for the rest.');
  if (weights.length > 3) flag('many-weights', `Weights in view: ${weights.join(', ')}. Use two, three at most.`);
  if (sizes.length > 6) flag('many-sizes', `${sizes.length} font sizes in view: ${sizes.join(', ')}. Merge levels and separate them by weight and color.`);
  if (colors.length > 5) flag('many-grays', `${colors.length} neutral text colors in view. Use three roles: primary, secondary, tertiary.`);
  const faint = all.filter(t => t.contrast && t.contrast < (t.size >= 24 || (t.size >= 18.66 && t.weight >= 700) ? 3 : 4.5));
  if (faint.length) flag('too-faint', `${faint.length} text(s) under the contrast floor: ${faint.slice(0, 4).map(t => `"${short(t.text)}" ${t.contrast.toFixed(1)}:1`).join(', ')}.`);

  const score = (t) => (t.size / 16) * (t.weight >= 600 ? 1.5 : t.weight >= 500 ? 1.2 : 1) * Math.sqrt((t.contrast ?? 10) / 21);
  const loud = [
    ...all.map(t => ({ what: short(t.text), kind: t.action ? 'control' : 'text', style: `${t.size}px/${t.weight} ${t.contrast ? t.contrast.toFixed(1) + ':1' : 'on image'}`, score: score(t) })),
    ...solids.map(b => ({ what: short(b.innerText || b.value || ''), kind: 'solid button', style: 'filled', score: 2 })),
  ].sort((a, b) => b.score - a.score);
  return {
    scope: modal ? 'open modal' : `viewport ${innerWidth}x${innerHeight} at y=${Math.round(scrollY)}`,
    flags,
    loudest: loud.slice(0, 10).map(({ score, ...r }) => ({ ...r, score: +score.toFixed(2) })),
    styles: { texts: all.length, characters: total, sizes, weights, neutralColors: colors.length, solidButtons: solids.length },
  };
})()
