// The theme chosen (nav.js setTheme) on <html> before anything is drawn: a classic script in the head, no module
try { const t = localStorage.getItem('shipyard.theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; } catch { }
