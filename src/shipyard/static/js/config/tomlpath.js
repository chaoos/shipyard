// Where in the code form a server's error is: the TOML path it starts with ('codes.demo.variants.mine.cmake.preset: …')
// and the step of the form that holds it. Pure: no imports, no DOM.
const CODE_STEP = {path: 'code', branch: 'code', current: 'code', untracked: 'code', description: 'code', title: 'code',
  machines: 'where', envs: 'where', env: 'env', wrapper: 'env', vars: 'env', needs: 'env', requires_env: 'env', tunnel: 'tunnel',
  variants: 'variants', by: 'by', on: 'on', run: 'run'};
// the code form's step of a TOML path (by the key after 'codes.NAME.'; any other key of the code: Build); null: not a
// code's (a machine's: machines.M…)
export function stepOfPath(path) {
  const p = (path || '').split('.');
  if (p[0] !== 'codes' || p.length < 2) return null;
  return p.length < 3 ? 'code' : CODE_STEP[p[2]] || 'build';
}
// the dotted path an error starts with, up to the first ':' (a variant's name with ':' cuts it early: its step stays)
export function pathOf(msg) {
  const m = /^([\w-]+(?:\.[\w.%-]+)+):/.exec(msg || '');
  return m ? m[1] : null;
}
