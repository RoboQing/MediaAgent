import { html, render, useEffect, useMemo, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke, request } from './api.js';
import { AuthPage, LanHttpNotice, PasswordDialog } from './auth.js';
import { ChatPage, currentSession } from './chat.js';
import { needsSetup, initializeGuide, HealthProvider, Workbench } from './overview.js';
import { SettingsPage } from './settings/pages.js';
import { mappingInstance } from './settings/fields.js';
import { SetupPage } from './settings/guide.js';
import { connectionStatus, label, locale, pageTitle, plain, serviceName, settingsNav, settingsPages, t } from './strings.js';
import { Browse, browseRoute } from './browse/index.js';
import { WorkHistory } from './work-history.js';
import { ProposalReview } from './proposal-review.js';
import { JobReview } from './job-review.js';
import { GoalDetail, Pending } from './pending.js';
import { Brand, Icon, Notice, PlanInfo, reveal } from './ui.js';

import { matchesPage, sections } from './settings/policy.js';

function canonicalPath(hash) {
  const [pathname, query] = hash.replace(/^#\/?/, '').split('?');
  const [page, detail, ...rest] = pathname.split('/');
  if (page === 'settings') {
    const aliases = { organization: 'storage', usage: 'models', services: 'downloader', about: 'system', engines: 'system', uploads: 'system' };
    // ?field= names the setting a "去设置" link should reveal on that page.
    const field = new URLSearchParams(query).get('field') || (detail === 'organization' ? 'recognition.verify' : '');
    const validField = field && !/[\u0000-\u001f]/.test(field) && (field.length <= 200 || mappingInstance(field) !== null);
    const suffix = validField ? '?field=' + encodeURIComponent(field) : '';
    const fallback = Object.hasOwn(aliases, detail) ? aliases[detail] : detail;
    const target = suffix && !matchesPage(fallback, field)
      ? Object.keys(sections).find(page => matchesPage(page, field)) || fallback : fallback;
    return target !== 'overview' && Object.hasOwn(settingsPages, target) ? 'settings/' + target + suffix : 'settings';
  }
  if (page === 'assistant' || (page === 'chat' && !detail && !rest.length)) return 'chat/' + currentSession();
  if (page === 'chat') return 'chat/' + (/^[0-9a-f]{32}$/.test(detail) && !rest.length ? detail : 'invalid');
  if (page === 'jobs' && ['NEEDS_INPUT', 'NEEDS_APPROVAL'].includes(new URLSearchParams(query).get('status'))) {
    return 'workbench/pending';
  }
  if (['downloads', 'library', 'subtitles', 'attachments'].includes(page)) return browseRoute(page);
  if (page === 'workbench' && ['browse', 'organize'].includes(detail)) {
    return browseRoute(rest[0], rest[1], detail === 'organize' || !rest[0]);
  }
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

// Open, scroll to and focus the setting a "去设置" link names once its page has loaded.
function revealSetting(field) {
  const aliases = { 'library.defaults.movie': 'library.defaults',
    'plugins.installed': 'plugins', 'plugins.filters': 'plugins', 'plugins.catalog': 'plugins',
    'library.defaults.tv': 'library.defaults', 'library.exceptions': 'library.libraries', destinations: 'library.libraries' };
  const key = Object.hasOwn(aliases, field) ? aliases[field] : field;
  const target = document.querySelector('[data-key="' + CSS.escape(key) + '"]') || document.getElementById(key)
    || (key === 'library.libraries' && document.getElementById('library-editor'));
  if (!target || target.closest('[hidden]')) return false;
  for (let node = target.closest('details'); node; node = node.parentElement?.closest('details')) node.open = true;
  target.classList.add('setting-target');
  const control = target.matches('input:enabled, select:enabled, textarea:enabled') ? target :
    target.querySelector('input[type=radio]:checked:enabled') ||
    target.querySelector('input:enabled, select:enabled, textarea:enabled') ||
    target.querySelector('.lock-note, :scope fieldset button:enabled') || target.querySelector('button:enabled') || target;
  if (control.tabIndex < 0) control.tabIndex = -1;
  control.focus({ preventScroll: true });
  control.scrollIntoView({ block: 'center' });
  return true;
}

function workTitle(path) {
  const [, detail, tab] = path.split('/');
  if (!detail) return t('home');
  if (['browse', 'organize'].includes(detail)) return t(tab === 'downloads' ? 'downloadDetail' : tab);
  return t(({ jobs: 'planReview', goals: 'goalDetail', proposals: 'proposalDetail' })[detail] || detail);
}

function ShellFrame({ section, title, workbench, status, entries = [], account, onClick, children }) {
  return html`<div class="shell" onClick=${onClick}>
    <header class="topbar">
      <div class="brand-group">${account ? html`<a href="#/workbench" class="home-link"><${Brand} /></a>` : html`<${Brand} />`}</div>
      <nav id="navigation" class="top-nav" aria-label=${t('navigation')}>
        ${settingsNav.map(([target, name, icon]) => html`<a key=${target} role="link" href=${account ? '#/' + target : undefined} aria-disabled=${account ? undefined : 'true'}
          title=${name} aria-label=${name} aria-current=${target === section ? 'page' : undefined}
          aria-describedby=${target === 'workbench/pending' && status?.pending_count ? 'pending-count' : undefined}>
          <img alt="" width="20" height="20" src=${'/static/vendor/lucide/' + icon + '.svg'} /><span>${name}</span>
          ${target === 'workbench/pending' && status?.pending_count > 0 && html`<b id="pending-count" class="pending-badge">${status.pending_count}</b>`}</a>`)}
      </nav>
      <ul class="rail-connections" aria-label=${t('recentConnections')}>
        ${(entries.length ? entries : ['qbittorrent', 'tmdb', 'tmm', 'plex', 'model'].map(kind => ({kind, status: 'unknown'})))
          .map(entry => {
            const {kind, name} = entry;
            const status = connectionStatus(entry);
            const service = entry.type ? serviceName(entry) : label('kind', kind);
            const caption = [service, name, account ? label('connection', status) : t('signedOutAccount')].filter(Boolean).join(' · ');
            return html`<li key=${JSON.stringify([kind, name])} title=${caption} aria-label=${caption}>
              <i data-kind=${kind} data-status=${status}></i><span>${service}</span></li>`;
          })}</ul>
      ${account || html`<small class="signed-out-account">${t('signedOutAccount')}</small>`}

    </header>

    <div class="shell-topline">
      ${workbench ? html`<h1 tabindex="-1" data-route-heading>${title}</h1>` : html`<span>${title}</span>`}
      ${account && html`<a class="search-library" href="#/workbench/browse/library"><img width="16" height="16" alt="" src="/static/vendor/lucide/search.svg" />${t('titleSearch')}</a>`}
      <small>${status?.version && 'v' + status.version}</small></div>
    ${children}
  </div>`;
}

function Shell({ auth, path, syncAuth, replaceRoute, leaveGuard, followSetupLink }) {
  const [impact, setImpact] = useState(false);
  useEffect(() => {
    const saved = () => setImpact(true);
    window.addEventListener('plans-invalidated', saved);
    return () => window.removeEventListener('plans-invalidated', saved);
  }, []);
  const [route, query] = path.split('?');
  const [page, routeDetail, id, decisionId] = route.split('/');
  const organizedBrowse = page === 'workbench' && routeDetail === 'organize';
  const detail = organizedBrowse ? 'browse' : routeDetail;
  const settingField = page === 'settings' && query ? new URLSearchParams(query).get('field') : null;
  const [status, setStatus] = useState(null);
  const [pendingRevision, setPendingRevision] = useState(0);
  const [statusError, setStatusError] = useState('');
  const [overview, setOverview] = useState(null);
  const [connectionVersion, setConnectionVersion] = useState(0);
  const loadedConnectionVersion = useRef(-1);
  const connectionsChanged = () => setConnectionVersion(version => version + 1);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(null);
  const [signingOut, setSigningOut] = useState(false);
  const [accountError, setAccountError] = useState('');
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [completedSync, setCompletedSync] = useState(null);
  // Finishing setup takes the save result to the workbench.
  useEffect(() => { if (route !== 'workbench' || !completedSync) setImpact(false); }, [path]);
  useEffect(() => { if (route !== 'workbench') setCompletedSync(null); }, [route]);
  const [guide, setGuide] = useState(null);
  const guideInitialized = useRef(false);
  const guideQueue = useRef(Promise.resolve());
  const accountMenu = useRef(null);
  const workspace = useRef(null);
  const active = useRef(null);
  const lastChat = useRef(null);
  const statusRequest = useRef(null);
  if (page === 'chat') lastChat.current = detail || '';

  // Keep a route refresh behind any guide write started by the previous page.
  function withGuide(operation) {
    const result = guideQueue.current.then(operation);
    guideQueue.current = result.catch(() => {});
    return result;
  }

  function updateGuide(values, options = {}) {
    return withGuide(async () => {
      const saved = await invoke('update_guide_state', { values, ...options });
      const { settings_revision, download_status, ...progress } = saved;
      setGuide(progress);
      if (settings_revision !== undefined) return { revision: settings_revision, downloadStatus: download_status };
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
      await withGuide(async () => {
        const { state, firstVisit } = guideInitialized.current
          ? { state: await invoke('get_guide_state', {}, signal) }
          : await initializeGuide(signal);
        if (signal.aborted) return;
        guideInitialized.current = true;
        setGuide(state);
        if (firstVisit && needsSetup(result)) replaceRoute('setup');
      });
    } catch (failure) {
      if (!signal.aborted) {
        const message = errorText(failure);
        setStatusError(message);
        return message;
      }
    }
  }

  function pendingChanged() {
    setPendingRevision(value => value + 1);
    refreshStatus();
  }

  async function refresh() {
    const shellStatus = refreshStatus();
    active.current?.abort();
    active.current = new AbortController();
    const { signal } = active.current;
    setError('');
    setBusy(true);
    try {
      const home = page === 'workbench' && !detail;
      if (home || loadedConnectionVersion.current !== connectionVersion) {
        const summary = await invoke('web_overview', {}, signal);
        if (!signal.aborted) {
          loadedConnectionVersion.current = connectionVersion;
          setOverview(summary);
        }
      }
    } catch (failure) {
      if (!signal.aborted) {
        const message = errorText(failure);
        setError(message);
        return message;
      }
    } finally {
      if (!signal.aborted) setBusy(false);
    }
    return shellStatus;
  }

  useEffect(() => {
    refresh();
    window.addEventListener('focus', refreshStatus);
    return () => {
      window.removeEventListener('focus', refreshStatus);
      active.current?.abort();
      statusRequest.current?.abort();
    };
  }, [page, page === 'workbench' ? path : null, connectionVersion]);

  useEffect(() => {
    setRetry(null);
    accountMenu.current.open = false;
    const current = workspace.current.querySelector('.route:not([hidden])');
    const heading = document.querySelector('[data-route-heading]') || current?.querySelector('h1');
    heading?.focus();
    if (page === 'workbench') window.scrollTo(0, 0);
  }, [path]);

  useEffect(() => {
    if (!settingField) return;
    const observer = new MutationObserver(() => {
      if (revealSetting(settingField)) observer.disconnect();
    });
    if (!revealSetting(settingField)) observer.observe(workspace.current,
      {childList: true, subtree: true, attributeFilter: ['hidden']});
    return () => {
      observer.disconnect();
      workspace.current?.querySelector('.setting-target')?.classList.remove('setting-target');
    };
  }, [path]);

  async function logout() {
    setSigningOut(true);
    setAccountError('');
    try {
      await request('/api/auth/logout', {});
      replaceRoute('login');
      syncAuth();
    } catch (failure) {
      setAccountError(errorText(failure));
      accountMenu.current.open = true;
    } finally {
      setSigningOut(false);
    }
  }

  async function retryShell() {
    setRetry({ path, pending: true });
    const error = await refresh();
    setRetry({ path, error });
  }

  function changePassword() {
    accountMenu.current.open = false;
    setPasswordOpen(true);
  }

  const retryHere = retry?.path === path;
  const section = page === 'setup' ? 'settings' : page !== 'workbench' ? page :
    detail === 'browse' && !organizedBrowse ? 'workbench/browse/' + (id === 'downloads' ? id : 'library') :
    detail ? 'workbench/pending' : 'workbench';
  const title = page === 'workbench' ? workTitle(route) : page === 'setup' ? t('guide') :
    settingsNav.find(([target]) => target === section)[1];
  const heading = page === 'settings' && detail ?
    html`<a href="#/settings" aria-label=${settingsPages.overview}>${t('settings')}</a> › ${settingsPages[detail]}` :
    detail === 'jobs' ? html`${title}<${PlanInfo} />` : title;
  const account = html`<details class="account" ref=${accountMenu} onToggle=${event => {
        if (event.currentTarget.open) reveal(event.currentTarget.lastElementChild);
      }}>
        <summary aria-label=${t('account') + ' · ' + plain(auth.username)}>
          <${Icon} name="account" /><span>${plain(auth.username)}</span></summary>
        <div tabindex="-1"><button onClick=${changePassword}>${t('changePassword')}</button>
          <button disabled=${signingOut} onClick=${() => { if (!leaveGuard.current || leaveGuard.current({ leave: logout })) logout(); }}>${t(signingOut ? 'signingOut' : 'logout')}</button>
          ${accountError && html`<p class="notice" tabindex="-1" ref=${reveal} role="alert">${accountError}</p>`}</div>
      </details>`;
  return html`<${ShellFrame} section=${section} workbench=${page === 'workbench'} title=${heading} status=${status} entries=${overview?.integrations} account=${account} onClick=${followSetupLink}>
    <main class="workspace" ref=${workspace}>
      ${impact && html`<a ref=${reveal} class="notice" href="#/workbench/pending">${t('planImpactSaved')}</a>`}
      <${Notice} message=${error || statusError} />
      ${(error || statusError || retryHere && retry.pending) && html`<button
        onClick=${retryShell} disabled=${busy || retryHere && retry.pending}>${t(retryHere && retry.pending ? 'refreshing' : 'retry')}</button>`}
      ${retryHere && !retry.pending && html`<p tabindex="-1" ref=${reveal} role=${retry.error ? 'alert' : 'status'}>
        ${retry.error || t('refreshed')}</p>`}
      ${lastChat.current !== null && html`<div class="route" hidden=${page !== 'chat'}>
        <${ChatPage} active=${page === 'chat'} refreshOverview=${pendingChanged} selected=${lastChat.current} available=${status?.chat?.available ?? null}
          defaultExecution=${status?.execution} /></div>`}
      ${page !== 'chat' && html`<div class="route">
        ${page === 'workbench' && !detail && html`<${Workbench} onVersionChange=${refreshStatus} completedSync=${completedSync} overview=${overview} changed=${pendingChanged}
          file=${status?.file} banner=${status && guide && (needsSetup(status) || guide.inProgress) && !guide.dismissed}
          dismiss=${() => updateGuide({ dismissed: true })} />`}
        ${page === 'workbench' && detail && html`<div class="review-page" key=${path}>
          <nav class="review-links" aria-label=${t('workbench')}>${['pending','history','browse'].map(key => html`<a
            href=${'#/workbench/' + (key === 'browse' ? 'browse/downloads' : key)}
            aria-current=${key === detail && (key !== 'browse' || id === 'downloads') ? 'page' : undefined}>${t(key === 'browse' ? 'downloadDetail' : key)}</a>`)}</nav>
          ${detail === 'pending' && html`<${Pending} onVersionChange=${refreshStatus} revision=${pendingRevision} changed=${pendingChanged} />`}
          ${detail === 'history' && html`<${WorkHistory} onVersionChange=${refreshStatus} changed=${pendingChanged} />`}
          ${detail === 'proposals' && html`<${ProposalReview} id=${id} changed=${pendingChanged} />`}
          ${detail === 'jobs' && html`<${JobReview} id=${id} changed=${pendingChanged} />`}
          ${detail === 'goals' && html`<${GoalDetail} id=${id} decisionId=${decisionId} changed=${pendingChanged} />`}
          ${detail === 'browse' && html`<${Browse} organized=${organizedBrowse} tab=${id} plan=${decisionId} changed=${pendingChanged} />`}
        </div>`}
        ${page === 'settings' && detail === 'account' && html`<${LanHttpNotice} />`}
        ${page === 'settings' && html`<${SettingsPage} key=${detail} page=${detail} settingField=${settingField} connectionsChanged=${connectionsChanged} username=${auth.username} leaveGuard=${leaveGuard}
          available=${status?.chat?.available} refreshOverview=${pendingChanged} revealSetting=${revealSetting}
          connections=${overview?.integrations} version=${status?.version} changePassword=${changePassword} />`}
        ${page === 'setup' && guide && html`<${SetupPage} onFinished=${setCompletedSync} connectionsChanged=${connectionsChanged} guide=${guide} update=${updateGuide} leaveGuard=${leaveGuard} refreshOverview=${pendingChanged} />`}
      </div>`}
    </main>
    ${passwordOpen && html`<${PasswordDialog} onClose=${() => setPasswordOpen(false)}
      onSuccess=${() => { replaceRoute('login'); syncAuth(t('passwordChanged')); }} />`}
  <//>`;
}

function App() {
  const [language, updateLanguage] = useState(locale);
  const [auth, setAuth] = useState(null);
  const [hash, setHash] = useState(location.hash);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const current = useRef(null);
  const currentRoute = useRef(hash);
  currentRoute.current = hash;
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
      if (delta && canonicalPath(location.hash) !== canonicalPath(currentRoute.current) && leaveGuard.current &&
          !leaveGuard.current({ leave: () => history.go(delta) })) {
        // Restore the setup entry without overwriting either side of a back/forward traversal.
        history.go(-delta);
        return;
      }
      historyIndex.current = index;
      setHash(location.hash);
    };
    const expired = event => syncAuth(plain(event.detail), true);
    const translated = () => updateLanguage(locale);
    window.addEventListener('language-changed', translated);
    window.addEventListener('hashchange', route);
    window.addEventListener('signin-required', expired);
    syncAuth();
    return () => {
      current.current?.abort();
      window.removeEventListener('language-changed', translated);
      window.removeEventListener('hashchange', route);
      window.removeEventListener('signin-required', expired);
    };
  }, []);

  function followSetupLink(event) {
    const guard = leaveGuard.current;
    if (!guard || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.altKey) return;
    const link = event.target.closest('a[href^="#/"]');
    if (!link || link.target || canonicalPath(link.hash) === canonicalPath(currentRoute.current)) return;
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
    let title = pageTitle(page);
    if (signedIn && page === 'setup') title = t('guide');
    if (signedIn && page === 'workbench') title = workTitle(path);
    document.title = auth ? title + ' · ' + t('product') : t('product');
    if (signedIn && location.hash === hash && hash !== '#/' + path) replaceRoute(path);
  }, [auth, hash, path, language]);

  if (!auth) return html`<main class="auth-layout"><div class="auth-panel"><${Brand} />
    ${error ? html`<${Notice} message=${error} /><button onClick=${() => syncAuth()}>${t('retry')}</button>`
      : html`<p role="status">${t('loading')}</p>`}
  </div></main>`;
  if (!auth.authenticated || !auth.admin_exists) {
    return html`<${ShellFrame} title=${pageTitle(page)}><${AuthPage} key=${page} page=${page} message=${message} onSuccess=${() => syncAuth()} /><//>`;
  }
  return html`<${HealthProvider}><${Shell} auth=${auth} path=${path} syncAuth=${syncAuth} replaceRoute=${replaceRoute} leaveGuard=${leaveGuard} followSetupLink=${followSetupLink} /><//>`;
}

render(html`<${App} />`, document.getElementById('app'));
