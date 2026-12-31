// The theme chosen (nav.js setTheme) on <html> before anything is drawn, and whether it is an app's window (data-app: opened by its icon, no
// browser around it; navigator.standalone: an iPhone's): a classic script in the head, no module
try { const t = localStorage.getItem('shipyard.theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; } catch { }
if (navigator.standalone === true || matchMedia('(display-mode: standalone)').matches) document.documentElement.dataset.app = '';
