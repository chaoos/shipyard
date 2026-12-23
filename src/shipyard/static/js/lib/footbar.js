// A phone's bar of commands at the bottom of the screen, there once something is chosen (css/phone.css .footbar; what is below
// it: --foot): what is chosen, the button that ends it always in reach, the commands scrolling sideways (keep: where they were
// scrolled to, kept as it is drawn anew). Of Data points and of a study's Builds
export const footBarHtml = (said, end, cmds, {cls = '', keep = ''} = {}) =>
  `<div class="cmdbar footbar on ${cls}"><span class="said" role="status">${said}</span>${cmds ? `<span class="cmds"${keep ? ` data-keep="${keep}"` : ''}>${cmds}</span>` : ''}<span class="fend">${end}</span></div>`;
