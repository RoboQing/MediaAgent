import { html, render, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke, request } from './api.js';
import { AuthPage, PasswordDialog } from './auth.js';
import { ChatPage } from './chat.js';
import { Overview, jobsLink } from './overview.js';
import { label, navigation, pageTitle, plain, t } from './strings.js';
import { Brand, ConfigGuideLink, Icon, Notice } from './ui.js';

const pages = Object.keys(navigation);

function SettingsPage() {
  return html`<h1>${t('settings')}</h1>
    <section class="panel"><p>${t('settingsHint')}</p>
      <ul><li><${ConfigGuideLink}>${t('firstConfiguration')}<//></li>
        <li><${ConfigGuideLink} model>${t('modelConfiguration')}<//></li></ul>
    </section>`;
}

function Shell({ auth, page, syncAuth }) {
  const [overview, setOverview] = useState(null);
  const [jobs, setJobs] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [accountError, setAccountError] = useState('');
  const [navOpen, setNavOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [chatVisited, setChatVisited] = useState(page === 'assistant');
  const accountMenu = useRef(null);
  const active = useRef(null);

  async function refresh() {
    active.current?.abort();
    active.current = new AbortController();
    const { signal } = active.current;
    setError('');
    setBusy(true);
    const [summary, recent] = await Promise.allSettled([
      invoke('web_overview', {}, signal), invoke('list_jobs', { limit: 10 }, signal),
    ]);
    if (signal.aborted) return;
    if (summary.status === 'fulfilled') setOverview(summary.value);
    if (recent.status === 'fulfilled') setJobs(recent.value);
    const failed = [summary, recent].find(result => result.status === 'rejected');
    if (failed) setError(errorText(failed.reason));
    setBusy(false);
  }

  useEffect(() => {
    refresh();
    return () => active.current?.abort();
  }, []);

  useEffect(() => {
    setNavOpen(false);
    if (page === 'assistant') setChatVisited(true);
  }, [page]);

  async function logout() {
    accountMenu.current.open = false;
    setAccountError('');
    try {
      await request('/api/auth/logout', {});
      syncAuth();
    } catch (failure) {
      setAccountError(errorText(failure));
    }
  }

  function changePassword() {
    accountMenu.current.open = false;
    setPasswordOpen(true);
  }

  return html`<div class="shell">
    <header class="topbar">
      <div class="brand-group"><button class="nav-toggle" aria-label=${t('menu')} aria-controls="navigation"
        aria-expanded=${navOpen} onClick=${() => setNavOpen(!navOpen)}><${Icon} name="menu" /></button>
        <a href="#/overview" class="home-link"><${Brand} /></a></div>
      <div class="policy">${overview && html`
        <span>${t('mode')} <b>${label('mode', overview.mode)}</b></span>
        <span>${label('approval', overview.approval)}</span><span>${label('execution', overview.execution)}</span>`}
      </div>
      <div class="badges">${['NEEDS_APPROVAL', 'NEEDS_INPUT'].map(status => html`
        <a href=${jobsLink(status)} key=${status}>${label('job', status)} <b>${plain(overview?.jobs[status])}</b></a>`)}
      </div>
      <details class="account" ref=${accountMenu}>
        <summary aria-label=${t('account') + ' · ' + plain(auth.username)}>
          <${Icon} name="account" /><span>${plain(auth.username)}</span></summary>
        <div><button onClick=${changePassword}>${t('changePassword')}</button>
          <button onClick=${logout}>${t('logout')}</button></div>
      </details>
    </header>

    <nav id="navigation" class=${navOpen ? 'sidebar open' : 'sidebar'} aria-label=${t('navigation')}>
      ${pages.map(id => html`<a key=${id} href=${'#/' + id} aria-current=${id === page ? 'page' : undefined}
        onClick=${() => setNavOpen(false)}>
        <${Icon} name=${id} />${navigation[id]}
        ${id === 'approvals' && overview && html`<small>${plain(overview.jobs.NEEDS_APPROVAL)}</small>`}
      </a>`)}
    </nav>
    <main class="workspace">
      <${Notice} message=${accountError} />
      ${(page === 'assistant' || chatVisited) && html`<div hidden=${page !== 'assistant'}>
        <${ChatPage} available=${overview?.chat?.available ?? (busy ? null : true)} /></div>`}
      ${page === 'overview' && html`<${Overview} overview=${overview} jobs=${jobs} error=${error} busy=${busy} refresh=${refresh} />`}
      ${page === 'settings' && html`<${SettingsPage} />`}
      ${!['overview', 'assistant', 'settings'].includes(page) && html`
        <h1>${pageTitle(page)}</h1><div class="placeholder"><${Icon} name=${page} /><p>${t('upcoming')}</p></div>`}
    </main>
    ${passwordOpen && html`<${PasswordDialog} onClose=${() => setPasswordOpen(false)}
      onSuccess=${() => syncAuth(t('passwordChanged'))} />`}
  </div>`;
}

function App() {
  const [auth, setAuth] = useState(null);
  const [hash, setHash] = useState(location.hash);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const current = useRef(null);

  async function syncAuth(notice = '', forceLogin = false) {
    current.current?.abort();
    current.current = new AbortController();
    const { signal } = current.current;
    setAuth(null);
    setError('');
    setMessage(notice);
    try {
      // Signed-out sessions need a fresh pre-session token before another login.
      const state = await request('/api/auth/state', undefined, signal);
      if (!signal.aborted) setAuth(forceLogin ? { ...state, authenticated: false } : state);
    } catch (failure) {
      if (!signal.aborted) setError(errorText(failure));
    }
  }

  useEffect(() => {
    const route = () => setHash(location.hash);
    const expired = event => syncAuth(label('message', event.detail), true);
    window.addEventListener('hashchange', route);
    window.addEventListener('signin-required', expired);
    syncAuth();
    return () => {
      current.current?.abort();
      window.removeEventListener('hashchange', route);
      window.removeEventListener('signin-required', expired);
    };
  }, []);

  const requested = hash.slice(2).split('?')[0];
  let page;
  if (auth && !auth.admin_exists) page = 'setup';
  else if (auth && !auth.authenticated) page = 'login';
  else page = pages.includes(requested) ? requested : 'overview';

  useEffect(() => {
    document.title = auth ? pageTitle(page) + ' · ' + t('product') : t('product');
    if (auth && (requested !== page || !hash.startsWith('#/'))) {
      const canonical = '#/' + page;
      history.replaceState(null, '', canonical);
      setHash(canonical);
    }
  }, [auth, hash, page]);

  if (!auth) return html`<main class="auth-layout"><div class="auth-panel"><${Brand} />
    ${error ? html`<${Notice} message=${error} /><button onClick=${() => syncAuth()}>${t('retry')}</button>`
      : html`<p role="status">${t('loading')}</p>`}
  </div></main>`;
  if (!auth.authenticated || !auth.admin_exists) {
    return html`<${AuthPage} key=${page} page=${page} auth=${auth} message=${message} onSuccess=${() => syncAuth()} />`;
  }
  return html`<${Shell} auth=${auth} page=${page} syncAuth=${syncAuth} />`;
}

render(html`<${App} />`, document.getElementById('app'));
