
(() => {
  'use strict';

  const STORE_URL = 'https://chromewebstore.google.com/detail/simo-for-chrome/efkhhpfjffihmjnncgabgnjnjobedjfh';

  // Public Chrome entry, including signed-out visitors.
  const sidebar = document.getElementById('simoSidebarPanel');
  const demo = document.getElementById('simoSidebarDemoOpenRC2');

  if (sidebar && !document.getElementById('simoChromeSidebarInstall')) {
    const style = document.createElement('style');
    style.id = 'simoChromeSidebarInstallStyles';
    style.textContent = `
      #simoChromeSidebarInstall {
        display:flex; align-items:center; gap:10px; box-sizing:border-box;
        width:calc(100% - 8px); margin:9px 4px 12px; padding:11px 12px;
        color:#f2f9ff; text-decoration:none; border:1px solid #69b8e5;
        border-radius:12px; background:linear-gradient(135deg,#0b4770,#193b69);
        font:inherit; box-shadow:0 5px 17px rgba(0,0,0,.18);
      }
      #simoChromeSidebarInstall:hover {background:#155987;border-color:#a0deff;}
      #simoChromeSidebarInstall:focus-visible {outline:2px solid #9cdeff;outline-offset:3px;}
      #simoChromeSidebarInstall .simo-chrome-icon {font-size:22px;flex-shrink:0;}
      #simoChromeSidebarInstall .simo-chrome-label {min-width:0;line-height:1.3;}
      #simoChromeSidebarInstall strong {display:block;font-size:12px;}
      #simoChromeSidebarInstall small {display:block;font-size:10px;color:#c4e6fa;margin-top:3px;}
    `;
    document.head.appendChild(style);

    const link = document.createElement('a');
    link.id = 'simoChromeSidebarInstall';
    link.href = STORE_URL;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.setAttribute('aria-label', 'Get Simo for Chrome from the Chrome Web Store');
    link.innerHTML = '<span class="simo-chrome-icon" aria-hidden="true">🧩</span><span class="simo-chrome-label"><strong>Get Simo for Chrome</strong><small>Install from Chrome Web Store</small></span>';

    if (demo && demo.parentElement === sidebar) demo.after(link);
    else sidebar.prepend(link);
  }

  // Preserve existing Settings discovery behavior.
  const settings = document.getElementById('settingsBtn');
  if (!settings) return;

  settings.addEventListener('click', () => {
    const theme = document.getElementById('settingsThemeDefault')?.closest('section');
    const existing = document.getElementById('simoChromeSettingsLink');
    const signedIn = Boolean((window.__SIMO_ACCOUNT_CONTEXT__ || window.SIMO_BOOT)?.loggedIn);

    if (existing) {
      existing.hidden = !signedIn;
      return;
    }

    if (!theme || !signedIn) return;

    const link = document.createElement('a');
    link.id = 'simoChromeSettingsLink';
    link.href = STORE_URL;
    link.textContent = 'Simo for Chrome';
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.style.color = 'inherit';
    theme.before(link);
  });
})();
