// The browser tab's title: what runs and what failed (also seen from another tab), what is open, its view. Pure: no imports
const VIEWS = {builds: 'Builds', run: 'Runs', config: 'Configuration'};
export const pageTitle = ({view, what = '', running = 0, failed = 0}) =>
  `${running ? `▶${running} ` : ''}${failed ? `✕${failed} ` : ''}${what ? what + ' · ' : ''}${VIEWS[view]} — Shipyard`;
