// The page's routes: what the URL's hash says is shown, read (parseRoute) and written (formatRoute) one way. A route
// is one of
//   {view: 'activity', study, machine, code, who}  (the start page: '' each but the one its log is filtered by)
//   {view: 'builds', cell: {code, machine, variant} | null, alts: [[c, m, v] …], build: ID | null, tab, q, st, m, c}
//   {view: 'runs', study | null, isNew, tab, step, run: ID | null, batch: ID | null, data: TEXT | null, open: [ID …] | null, as: 'list' | null,
//    point: 'TARGET/SLUG' | null, att: ID | null, popen: ['TARGET/SLUG' …] | null, job: ID | null, collect: ID | null}
//     (tab: overview, the study's own page, first; run, batch, as: null (the runs of before: their links read as /run/ID,
//     Data points); open: the run tabs open, in their order; point: a data point's tab shown, tab 'point', att: the attempt
//     shown in it; popen: the data points' tabs open, in their order; job, collect: of tab jobs, the job (its id here) or the Run gone to)
//   {view: 'runid', run: ID}  (a run by its id alone)
//   {view: 'config', kind | null, name | null, isNew, tab, step}
//   {view: 'config', kind: 'cleanup', name: null, isNew: false, tab: 'form', step: null, machine | null}  (Clean up: of all machines, or one)
//   {view: 'config', kind: 'settings', name: null, isNew: false, tab: 'form', step: null}  (shipyard's own settings)
//   {view: 'unknown', raw}
// The hash: a path, then ?query. Activity: /activity, also '' and '/' (the start page); ?study= machine= code= (of one; the
// first given) who= (you, shipyard, outside). Builds: /builds (no cell; '' with a query of its own, a link of before), CELL = code[:variant]@machine[%25env], /build/ID; ?tab= q= st=
// m= c= (the detail's tab, with a cell or build only; the filter typed, the state chip, the machines and codes picked).
// Runs: /runs, /runs/+new, /runs/STUDY[/TAB[/STEP]] (none: its Overview; TAB: points, jobs, builds, verify, process, plot,
// results, settings; STEP: of settings; runs, a link of before: points), /runs/STUDY/run/ID (a run's tab of before: /run/ID);
// /runs/STUDY/point/TARGET/SLUG (a data point's tab; ?att=ID: the attempt
// shown in it); /runs/STUDY/jobs?job=ID, ?run=ID (this job, this Run brought into sight, once: a notification's; the URL then without);
// ?popen=TARGET/SLUG,… (the data points' tabs open, as open); ?batch= (a link of before: Data points); ?data= (the runs
// process, plot and results take: a selection, lib/selection.js, or the name of a saved one; none: the current ones);
// ?trial, ?kept=K of an old link: nothing now. /run/ID: a run; /run/NAME: an old link, a study.
// Config: /config[/KIND[/NAME|_new[/toml|test|history|STEP]]] (test: a machine's only), /config/cleanup?machine=M (Clean up, M
// only; none: all), /config/settings. What is as it is anyway (tab log, runs, form; the first step) is not written; a segment more than a route has is dropped (its base shown). Pure: no imports, no DOM.
const BUILD_TABS = ['log', 'env', 'configure', 'build', 'install', 'test', 'conflog', 'why', 'warn', 'fp', 'next'];
const ST_KEYS = ['new', 'stale', 'failed', 'running', 'never', 'remote'];
const RUN_TABS = ['overview', 'points', 'jobs', 'builds', 'verify', 'process', 'plot', 'results', 'settings'];
export const DATA_TABS = ['process', 'plot', 'results'];  // (those with the Data selector: runs/data.js)
const FORM_STEPS = ['where', 'varies', 'repeats', 'build', 'files', 'steps', 'job', 'script', 'preview', 'outputs', 'summary'];
const OLD_STEPS = {patch: 'build'};  // (a tab of before: where it is now)
const CFG_TABS = ['form', 'toml', 'test', 'history'];  // (test: a machine's only)
const CFG_STEP_KEYS = {machines: ['machine', 'builds', 'envs', 'run', 'runenvs', 'summary'],
  codes: ['code', 'where', 'env', 'build', 'tunnel', 'by', 'on', 'variants', 'run', 'summary']};
const ACT_WHO = ['you', 'shipyard', 'outside'];
const CELL_RE = /^[\w.-]+(:[\w.\/:-]+)?@[\w.%\/:-]+$/;

// the readings of code@machine:variant or code:variant@machine (each part may be left out): names may have
// colons (gnu:12), so code@daint%gnu:12:debug is daint%gnu with 12:debug, or daint%gnu:12 with debug
export function specSplits(t) {
  const at = t.indexOf('@'), left = at < 0 ? t : t.slice(0, at), right = at < 0 ? '' : t.slice(at + 1);
  const c = left.indexOf(':'), code = c < 0 ? left : left.slice(0, c), variant = c < 0 ? '' : left.slice(c + 1);
  if (c >= 0 || at < 0) return [[code, right, variant]];
  const out = [[code, right, '']];
  for (let i = 0; i < right.length; i++) if (right[i] === ':') out.push([code, right.slice(0, i), right.slice(i + 1)]);
  return out;
}
const dec = x => { try { return decodeURIComponent(x); } catch { return x; } };  // (a bare % typed in: as it is)
// a value in the query: what a hash may hold as it is (@ : , /) left so, to stay readable
const enc = x => encodeURIComponent(x).replace(/%(40|3A|2C|2F)/g, s => decodeURIComponent(s));
function readQuery(s) {
  const o = {};
  for (const kv of s.split('&')) {
    if (!kv) continue;
    const i = kv.indexOf('=');
    o[dec(i < 0 ? kv : kv.slice(0, i))] = i < 0 ? '' : dec(kv.slice(i + 1));
  }
  return o;
}
const builds = (cell, alts, build, o) => ({view: 'builds', cell, alts, build, tab: (cell || build !== null) && BUILD_TABS.includes(o.tab) ? o.tab : 'log',
  q: o.q || '', st: ST_KEYS.includes(o.st) ? o.st : '', m: o.m || '', c: o.c || ''});
const runs = (study, more = {}) => ({view: 'runs', study, isNew: false, tab: 'overview', step: null, run: null, batch: null, data: null, open: null, as: null,
  point: null, att: null, popen: null, job: null, collect: null, ...more});
// (a data point's tab: TARGET/SLUG, neither with a / or a comma)
const PT_KEY = /^[^,\/]+\/[^,\/]+$/;
const encPt = x => enc(x).replace(/%3D/g, '=');  // (a slug's n=1: as it is)
const ptKeys = s => { const ks = [...new Set((s || '').split(',').filter(k => PT_KEY.test(k)))]; return ks.length ? ks : null; };
// (?open=: the ids, each once; none: null)
const openIds = s => { const ids = [...new Set((s || '').split(',').filter(x => /^\d+$/.test(x)).map(Number))]; return ids.length ? ids : null; };
const config = (kind, name, isNew, tab, step) => ({view: 'config', kind, name, isNew, tab, step});
// (of one study, machine or code: the first of them given)
function activity(o) {
  const k = ['study', 'machine', 'code'].find(x => /^[\w.-]+$/.test(o[x] || ''));
  return {view: 'activity', study: '', machine: '', code: '', ...(k ? {[k]: o[k]} : {}), who: ACT_WHO.includes(o.who) ? o.who : ''};
}
const BUILDS_Q = ['q', 'st', 'm', 'c', 'tab'];

export function parseRoute(hash) {
  const raw = (hash || '').replace(/^#/, ''), qi = raw.indexOf('?');
  let path = qi < 0 ? raw : raw.slice(0, qi);
  const o = readQuery(qi < 0 ? '' : raw.slice(qi + 1)), unknown = {view: 'unknown', raw};
  if (!path.startsWith('/') && dec(path).startsWith('/')) path = dec(path);  // (a hash encoded as a whole)
  if (!path || path === '/') return BUILDS_Q.some(k => k in o) ? builds(null, [], null, o) : activity(o);
  if (path === '/activity') return activity(o);
  if (path === '/builds') return builds(null, [], null, o);
  if (!path.startsWith('/')) {
    const h = dec(path);
    if (!CELL_RE.test(h)) return unknown;
    const alts = specSplits(h), [c, m, v] = alts[0];
    return builds({code: c, machine: m, variant: v || 'default'}, alts, null, o);
  }
  const s = path.slice(1).split('/').map(dec);
  if (s[0] === 'build') return /^\d+$/.test(s[1] || '') ? builds(null, [], +s[1], o) : unknown;
  if (s[0] === 'run' && /^\d+$/.test(s[1] || '')) return {view: 'runid', run: +s[1]};
  if (s[0] === 'run' || s[0] === 'runs') {
    if (!s[1]) return runs(null);
    if (s[1] === '+new' && s[0] === 'runs') return runs(null, {isNew: true});
    if (!/^[\w.-]+$/.test(s[1])) return unknown;
    if (s[0] === 'run') return runs(s[1]);  // (the old link of a study)
    const batch = /^\d+$/.test(o.batch || '') ? +o.batch : null, open = openIds(o.open), popen = ptKeys(o.popen);
    if (s[2] === 'point' && s[3] && s[4] && PT_KEY.test(`${s[3]}/${s[4]}`)) {
      const point = `${s[3]}/${s[4]}`, all = popen && (popen.includes(point) ? popen : [...popen, point]);  // (the one shown: open too)
      return runs(s[1], {tab: 'point', point, att: /^\d+$/.test(o.att || '') ? +o.att : null, open, popen: all && all.length > 1 ? all : null});
    }
    if (s[2] === 'run' && /^\d+$/.test(s[3] || '')) return {view: 'runid', run: +s[3]};  // (a run's tab of before: its attempt, by its id)
    const tab = s[2] === 'runs' || (batch !== null && !s[2]) ? 'points' : RUN_TABS.includes(s[2]) ? s[2] : 'overview';  // (Runs, a batch of before: Data points)
    const st = OLD_STEPS[s[3]] || s[3], step = tab === 'settings' && FORM_STEPS.includes(st) && st !== FORM_STEPS[0] ? st : null;
    const id = k => tab === 'jobs' && /^\d+$/.test(o[k] || '') ? +o[k] : null, job = id('job');
    return runs(s[1], {tab, step, data: (DATA_TABS.includes(tab) && (o.data || '').trim()) || null, open, popen, job, collect: job === null ? id('run') : null});
  }
  if (s[0] === 'config') {
    if (!s[1]) return config(null, null, false, 'form', null);
    if (s[1] === 'cleanup') return {...config('cleanup', null, false, 'form', null), machine: /^[\w-]+$/.test(o.machine || '') ? o.machine : null};
    if (s[1] === 'settings') return config('settings', null, false, 'form', null);
    if (!(s[1] in CFG_STEP_KEYS)) return unknown;
    if (!s[2]) return config(s[1], null, false, 'form', null);
    if (!/^[\w-]+$/.test(s[2])) return unknown;
    const isNew = s[2] === '_new', steps = CFG_STEP_KEYS[s[1]];
    const tab = CFG_TABS.includes(s[3]) && (s[3] !== 'test' || s[1] === 'machines') ? s[3] : 'form', step = tab === 'form' && steps.includes(s[3]) && s[3] !== steps[0] ? s[3] : null;
    return config(s[1], isNew ? null : s[2], isNew, tab, step);
  }
  return unknown;
}

// the hash of a route (fields left out: as a parse without them gives)
export function formatRoute(r) {
  const qs = kv => { const s = kv.filter(([, v]) => v !== '' && v != null).map(([k, v, raw]) => v === true ? k : `${k}=${raw ? v : enc(String(v))}`).join('&'); return s ? '?' + s : ''; };
  if (r.view === 'activity') return '#/activity' + qs([['study', r.study], ['machine', r.machine], ['code', r.code], ['who', r.who]]);
  if (r.view === 'builds') {
    const c = r.cell, path = r.build != null ? `/build/${r.build}`
      : c ? `${c.code}${c.variant && c.variant !== 'default' ? ':' + c.variant : ''}@${c.machine.replace(/%/g, '%25')}` : '/builds';
    return '#' + path + qs([['tab', r.tab === 'log' || path === '/builds' ? '' : r.tab], ['q', r.q], ['st', r.st === 'all' ? '' : r.st], ['m', r.m], ['c', r.c]]);
  }
  if (r.view === 'runs') {
    if (r.run != null && r.study) return `#/run/${r.run}`;  // (a run of before: by its id, its attempt)
    const pt = r.point && PT_KEY.test(r.point) ? r.point.split('/') : null;
    const tab = pt ? 'point' : r.tab === 'runs' || (!r.tab && r.batch != null) ? 'points' : r.tab && r.tab !== 'run' && r.tab !== 'point' ? r.tab : 'overview';  // (Runs, a batch of before: Data points)
    const sub = pt ? `/point/${encPt(pt[0])}/${encPt(pt[1])}` : tab !== 'overview' ? `/${tab}${tab === 'settings' && r.step && r.step !== FORM_STEPS[0] ? '/' + r.step : ''}` : '';
    const open = (r.open || []).length ? r.open.join(',') : '';
    const popen = (r.popen || []).length && !(pt && r.popen.length === 1 && r.popen[0] === r.point) ? r.popen.map(encPt).join(',') : '';
    return '#/runs' + (r.isNew ? '/+new' : r.study ? `/${encodeURIComponent(r.study)}${sub}${qs([...DATA_TABS.includes(tab) ? [['data', r.data === 'current' ? '' : r.data]] : [], ...pt ? [['att', r.att]] : [], ...tab === 'jobs' ? [['job', r.job], ['run', r.job == null ? r.collect : null]] : [], ['open', open], ['popen', popen, true]])}` : '');
  }
  if (r.view === 'runid') return `#/run/${r.run}`;
  if (r.view === 'config' && r.kind === 'cleanup') return '#/config/cleanup' + qs([['machine', r.machine]]);
  if (r.view === 'config' && r.kind === 'settings') return '#/config/settings';
  if (r.view === 'config') {
    const steps = CFG_STEP_KEYS[r.kind] || [], one = r.isNew ? '_new' : r.name;
    const sub = r.tab && r.tab !== 'form' && (r.tab !== 'test' || r.kind === 'machines') ? '/' + r.tab : r.step && r.step !== steps[0] && steps.includes(r.step) ? '/' + r.step : '';
    return '#/config' + (r.kind ? `/${r.kind}` + (one ? `/${one}${sub}` : '') : '');
  }
  return '#' + (r.raw || '');
}
// a cell's own route (the default variant left out; the % of M%E written %25: the URL's escape of itself)
export const cellHash = cell => formatRoute({view: 'builds', cell, tab: 'log'});
