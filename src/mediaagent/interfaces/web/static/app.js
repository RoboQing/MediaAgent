import { html, render, useEffect, useMemo, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke, request } from './api.js';
import { AuthPage, PasswordDialog } from './auth.js';
import { ChatPage, currentSession } from './chat.js';
import { needsSetup, readGuide, storeGuide, Workbench } from './overview.js';
import { SettingsPage } from './settings/pages.js';
import { SetupPage } from './settings/guide.js';
import { label, navigation, pageTitle, plain, settingsPages, t } from './strings.js';
import { Browse, browseRoute } from './browse/index.js';
import { WorkHistory } from './work-history.js';
import { ProposalReview } from './proposal-review.js';
import { JobReview } from './job-review.js';
import { GoalDetail, Pending } from './pending.js';
import { Brand, Icon, Notice } from './ui.js';

function canonicalPath(hash) {
  const [pathname, query] = hash.replace(/^#\/?/, '').split('?');
  const [page, detail, ...rest] = pathname.split('/');
  if (page === 'settings') return 'settings/' + (Object.hasOwn(settingsPages, detail) ? detail : 'models');
  if (page === 'assistant' || (page === 'chat' && !detail && !rest.length)) return 'chat/' + currentSession();
  if (page === 'chat') return 'chat/' + (/^[0-9a-f]{32}$/.test(detail) && !rest.length ? detail : 'invalid');
  if (page === 'jobs' && ['NEEDS_INPUT', 'NEEDS_APPROVAL'].includes(new URLSearchParams(query).get('status'))) {
    return 'workbench/pending';
  }
  if (['downloads', 'library', 'subtitles', 'attachments'].includes(page)) return browseRoute(page);
  if (page === 'workbench' && detail === 'browse') return browseRoute(...rest);
  if (page === 'approvals') return 'workbench/pending';
  if (page === 'jobs' || page === 'goals') return 'workbench/history';
  if (page === 'setup') return 'setup';
  if (page === 'workbench' && ['jobs', 'proposals', 'goals'].includes(detail)
      && rest.length && rest.length <= (detail === 'goals' ? 2 : 1) && rest.every(id => /^[0-9a-f]{32}$/.test(id))) {
    return [page, detail, ...rest].join('/');
  }
  if (page === 'workbench' && ['pending', 'history'].includes(detail)) return 'workbench/' + detail;
  return 'workbench';
}

function Shell({ auth, path, syncAuth, replaceRoute, leaveGuard, followSetupLink }) {
  const [page, detail, id, decisionId] = path.split('/');
  const [status, setStatus] = useState(null);
  const [pendingRevision, setPendingRevision] = useState(0);
  const [statusError, setStatusError] = useState('');
  const [overview, setOverview] = useState(null);
  const [jobs, setJobs] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [accountError, setAccountError] = useState('');
  const [navOpen, setNavOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [guide, setGuide] = useState(readGuide);
  const accountMenu = useRef(null);
  const workspace = useRef(null);
  const active = useRef(null);
  const lastChat = useRef(null);
  const statusRequest = useRef(null);
  if (page === 'chat') lastChat.current = detail || '';

  function updateGuide(values) {
    setGuide(previous => {
      const next = { ...previous, ...values };
      storeGuide(next);
      return next;
    });
  }

  async function refreshStatus() {
    statusRequest.current?.abort();
    statusRequest.current = new AbortController();
    const { signal } = statusRequest.current;
    setStatusError('');
    try {
      const result = await invoke('web_shell_status', {}, signal);
      if (signal.aborted) return;
      setStatus(result);
      if (!guide.seen) {
        updateGuide({ seen: true });
        if (needsSetup(result)) replaceRoute('setup');
      }
    } catch (failure) {
      if (!signal.aborted) setStatusError(errorText(failure));
    }
  }

  function pendingChanged() {
    setPendingRevision(value => value + 1);
    refreshStatus();
  }

  async function refresh() {
    refreshStatus();
    active.current?.abort();
    active.current = new AbortController();
    const { signal } = active.current;
    setError('');
    setBusy(true);
    try {
      if (page === 'workbench' && !detail) {
        const [summary, recent] = await Promise.all([invoke('web_overview', {}, signal),
          invoke('list_jobs', { limit: 10 }, signal)]);
        if (!signal.aborted) { setOverview(summary); setJobs(recent); }
      }
    } catch (failure) {
      if (!signal.aborted) setError(errorText(failure));
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  useEffect(() => {
    refresh();
    return () => { active.current?.abort(); statusRequest.current?.abort(); };
  }, [page, page === 'workbench' ? path : null]);

  useEffect(() => {
    setNavOpen(false);
    accountMenu.current.open = false;
    const current = workspace.current.querySelector('.route:not([hidden])');
    const heading = current?.querySelector('[data-route-heading]') || current?.querySelector('h1');
    heading?.focus();
  }, [path]);

  async function logout() {
    accountMenu.current.open = false;
    setAccountError('');
    try {
      await request('/api/auth/logout', {});
      replaceRoute('login');
      syncAuth();
    } catch (failure) {
      setAccountError(errorText(failure));
    }
  }

  function changePassword() {
    accountMenu.current.open = false;
    setPasswordOpen(true);
  }

  return html`<div class="shell" onClick=${followSetupLink}>
    <header class="topbar">
      <div class="brand-group"><button class="nav-toggle" aria-label=${t('menu')} aria-controls="navigation"
        aria-expanded=${navOpen} onClick=${() => setNavOpen(!navOpen)}><${Icon} name="menu" /></button>
        <a href="#/workbench" class="home-link"><${Brand} /></a></div>
      <nav id="navigation" class=${navOpen ? 'top-nav open' : 'top-nav'} aria-label=${t('navigation')}>
        ${['chat', 'workbench', 'settings'].map(id => html`<a key=${id} href=${id === 'settings' ? '#/settings/models' : '#/' + id}
          aria-current=${page === id ? 'page' : undefined} onClick=${() => setNavOpen(false)}>
          ${navigation[id]}${id === 'workbench' && status && html`<b class="pending-badge" aria-label=${t('pending') + ' ' + status.pending_count}>${status.pending_count}</b>`}</a>`)}
      </nav>
      <details class="account" ref=${accountMenu}>
        <summary aria-label=${t('account') + ' · ' + plain(auth.username)}>
          <${Icon} name="account" /><span>${plain(auth.username)}</span></summary>
        <div><button onClick=${changePassword}>${t('changePassword')}</button>
          <button onClick=${() => { if (!leaveGuard.current || leaveGuard.current({ leave: logout })) logout(); }}>${t('logout')}</button></div>
      </details>
    </header>

    <main class="workspace" ref=${workspace}>
      <${Notice} message=${accountError} /><${Notice} message=${error || statusError} />
      ${(error || statusError) && html`<button onClick=${refresh} disabled=${busy}>${t('retry')}</button>`}
      ${lastChat.current !== null && html`<div class="route" hidden=${page !== 'chat'}>
        <${ChatPage} refreshOverview=${pendingChanged} selected=${lastChat.current} available=${status?.chat?.available ?? null} /></div>`}
      ${page !== 'chat' && html`<div class="route">
        ${page === 'workbench' && !detail && html`<${Workbench} overview=${overview} jobs=${jobs} busy=${busy} refresh=${refresh}
          file=${status?.file} banner=${status && (needsSetup(status) || guide.inProgress) && !guide.dismissed}
          dismiss=${() => updateGuide({ dismissed: true })} />`}
        ${page === 'workbench' && detail && html`<div class="review-page" key=${path}>
          <a href="#/workbench">${t('backWorkbench')}</a>
          <header class="page-heading"><h1 tabindex="-1" data-route-heading>${t(({ jobs: 'planReview', goals: 'goalDetail', proposals: 'proposalDetail' })[detail] || detail)}</h1></header>
          <nav class="review-links" aria-label=${t('workbench')}>${['pending','history','browse'].map(key => html`<a
            href=${'#/workbench/' + key} aria-current=${key === detail ? 'page' : undefined}>${t(key)}</a>`)}</nav>
          ${detail === 'pending' && html`<${Pending} revision=${pendingRevision} changed=${pendingChanged} />`}
          ${detail === 'history' && html`<${WorkHistory} changed=${pendingChanged} />`}
          ${detail === 'proposals' && html`<${ProposalReview} id=${id} changed=${pendingChanged} />`}
          ${detail === 'jobs' && html`<${JobReview} id=${id} changed=${pendingChanged} />`}
          ${detail === 'goals' && html`<${GoalDetail} id=${id} decisionId=${decisionId} changed=${pendingChanged} />`}
          ${detail === 'browse' && html`<${Browse} tab=${id} plan=${decisionId} changed=${pendingChanged} />`}
        </div>`}
        ${page === 'settings' && html`<${SettingsPage} page=${detail}
          showGuide=${status && needsSetup(status)} version=${status?.version} changePassword=${changePassword} />`}
        ${page === 'setup' && html`<${SetupPage} overview=${status} guide=${guide} update=${updateGuide} leaveGuard=${leaveGuard} />`}
      </div>`}
    </main>
    ${passwordOpen && html`<${PasswordDialog} onClose=${() => setPasswordOpen(false)}
      onSuccess=${() => { replaceRoute('login'); syncAuth(t('passwordChanged')); }} />`}
  </div>`;
}

function App() {
  const [auth, setAuth] = useState(null);
  const [hash, setHash] = useState(location.hash);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const current = useRef(null);
  const leaveGuard = useRef(null);
  const historyIndex = useRef(history.state?.routeIndex ?? 0);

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
    history.replaceState({ ...history.state, routeIndex: historyIndex.current }, '');
    const route = () => {
      const index = history.state?.routeIndex ?? historyIndex.current + 1;
      history.replaceState({ ...history.state, routeIndex: index }, '');
      const delta = index - historyIndex.current;
      if (delta && canonicalPath(location.hash) !== 'setup' && leaveGuard.current &&
          !leaveGuard.current({ leave: () => history.go(delta) })) {
        // Restore the setup entry without overwriting either side of a back/forward traversal.
        history.go(-delta);
        return;
      }
      historyIndex.current = index;
      setHash(location.hash);
    };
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

  function followSetupLink(event) {
    const guard = leaveGuard.current;
    if (!guard || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.altKey) return;
    const link = event.target.closest('a[href^="#/"]');
    if (!link || link.target || canonicalPath(link.hash) === 'setup') return;
    event.preventDefault();
    const hash = link.hash;
    const leave = () => {
      history.pushState({ routeIndex: ++historyIndex.current }, '', hash);
      setHash(hash);
    };
    if (guard({ leave })) leave();
  }

  function replaceRoute(path) {
    const next = '#/' + path;
    history.replaceState({ ...history.state, routeIndex: historyIndex.current }, '', next);
    setHash(next);
  }
  const signedIn = auth?.authenticated && auth?.admin_exists;
  const path = useMemo(() => canonicalPath(hash), [hash]);
  const page = signedIn ? path.split('/')[0] : auth?.admin_exists ? 'login' : 'setup';
  useEffect(() => {
    document.title = auth ? (signedIn && page === 'setup' ? t('guide') : pageTitle(page)) + ' · ' + t('product') : t('product');
    if (signedIn && location.hash === hash && hash !== '#/' + path) replaceRoute(path);
  }, [auth, hash, path]);

  if (!auth) return html`<main class="auth-layout"><div class="auth-panel"><${Brand} />
    ${error ? html`<${Notice} message=${error} /><button onClick=${() => syncAuth()}>${t('retry')}</button>`
      : html`<p role="status">${t('loading')}</p>`}
  </div></main>`;
  if (!auth.authenticated || !auth.admin_exists) {
    return html`<${AuthPage} key=${page} page=${page} auth=${auth} message=${message} onSuccess=${() => syncAuth()} />`;
  }
  return html`<${Shell} auth=${auth} path=${path} syncAuth=${syncAuth} replaceRoute=${replaceRoute} leaveGuard=${leaveGuard} followSetupLink=${followSetupLink} />`;
}

render(html`<${App} />`, document.getElementById('app'));
