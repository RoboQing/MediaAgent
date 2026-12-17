import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { t } from './strings.js';

const paths = {
  overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  downloads: 'M12 3v12m-5-5 5 5 5-5 M4 16v4h16v-4',
  approvals: 'M9 5H5v16h14V5h-4 M9 3h6v4H9z M8 13l3 3 5-6',
  jobs: 'M4 6h3m4 0h9 M4 12h3m4 0h9 M4 18h3m4 0h9',
  subtitles: 'M3 5h18v14H3z M6 11h4m3 0h5 M6 15h8',
  library: 'M4 4h4v16H4z M11 4v16 M14 5l4-1 4 15-4 1z',
  assistant: 'M3 4h18v13H9l-6 4z M7 9h10m-10 4h7',
  goals: 'M5 21V3m0 1c5-4 9 4 15 0v10c-6 4-10-4-15 0',
  settings: 'M3 7h7m4 0h7 M3 17h12m4 0h2 M10 4v6m5 4v6',
  refresh: 'M20 9a8 8 0 1 0 0 7 M20 3v6h-6',
  menu: 'M3 6h18 M3 12h18 M3 18h18',
  lock: 'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3',
  account: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21v-2a8 6 0 0 1 16 0v2',
  storage: 'M5 5h14l3 11v4H2v-4z M3 15h18 M16 18h2',
};

export function Icon({ name }) {
  return html`<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d=${paths[name]} /></svg>`;
}

let nextInfoId = 0;

export function Info({ label, text }) {
  const [id] = useState(() => 'info-' + ++nextInfoId);
  const [position, show] = useState('');
  function open(event) {
    const rect = event.currentTarget.getBoundingClientRect();
    const side = rect.left > window.innerWidth / 2 ? 'end' : 'start';
    show(side + (window.innerHeight - rect.bottom < 120 ? ' above' : ''));
  }
  return html`<span class=${'inline-info ' + position} onMouseEnter=${open} onMouseLeave=${e => {
    if (!e.currentTarget.contains(document.activeElement)) show('');
  }}><button type="button" aria-label=${label} aria-describedby=${id} aria-expanded=${Boolean(position)}
    onFocus=${open} onBlur=${() => show('')} onClick=${open}
    onKeyDown=${e => { if (e.key === 'Escape') show(''); }}>ⓘ</button>
    <span id=${id} role="tooltip" hidden=${!position}>${text}</span></span>`;
}

export function PlanInfo() {
  return html`<${Info} label="整理方案说明" text="整理方案：要把哪些文件、以什么名字、放到媒体库的哪里。" />`;
}

export function Brand() {
  return html`<span class="brand"><img width="32" height="32" src="/static/favicon.svg" alt="" />${t('product')}</span>`;
}

export function Notice({ message }) {
  return message && html`<p class="notice" role="alert">${message}</p>`;
}

// A stable mount ref for content revealed by the user. Instant scrolling also
// respects reduced-motion preferences when the site's scroll behavior changes.
export function reveal(node) {
  if (!node) return;
  // Preact can attach a child's ref before it inserts the enclosing table row.
  queueMicrotask(() => {
    if (!node.isConnected) return;
    node.focus({ preventScroll: true });
    node.scrollIntoView({ block: 'nearest', behavior: 'instant' });
  });
}

export function Disclosure({ title, children, className }) {
  return html`<details class=${className} onToggle=${event => {
    if (event.currentTarget.open) reveal(event.currentTarget.lastElementChild);
  }}><summary>${title}</summary><div tabindex="-1">${children}</div></details>`;
}

export function TmdbLink({ kind, id }) {
  if (!['movie', 'tv'].includes(kind) || !Number.isSafeInteger(Number(id)) || Number(id) <= 0) return null;
  return html`<a href=${'https://www.themoviedb.org/' + kind + '/' + Number(id)} target="_blank" rel="noreferrer">${t('tmdbId')} ${Number(id)}</a>`;
}

export function StorageLayout() {
  return html`<${Disclosure} title=${t('storageLayout')}>
    ${['layoutFolders', 'layoutMount', 'layoutSoft', 'layoutHard'].map(key => html`<p>${t(key)}</p>`)}
  </${Disclosure}>`;
}

// showModal makes the background inert and supplies Escape and focus restoration.
// Keep Tab on the form even in browsers that cycle from a modal to the address bar.
export function useModal() {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    function cycle(event) {
      if (event.key !== 'Tab') return;
      const controls = dialog.querySelectorAll('button:enabled, input:enabled, textarea:enabled, select:enabled, a[href]');
      const first = controls[0], last = controls[controls.length - 1];
      if (!first) return;
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    dialog.showModal();
    dialog.addEventListener('keydown', cycle);
    return () => {
      dialog.removeEventListener('keydown', cycle);
      dialog.close();
    };
  }, []);
  return ref;
}

export function ConfigGuideLink({ kind = 'storage', children }) {
  const pages = { model: 'models', storage: 'storage', mounts: 'storage', destinations: 'storage', libraries: 'storage',
    permissions: 'automation', automation: 'automation', plex: 'media', tmm: 'media', tmdb: 'media' };
  const page = Object.hasOwn(pages, kind) ? pages[kind] : 'downloader';
  const field = { destinations: 'destinations', libraries: 'library.libraries' }[kind];
  return html`<a href=${settingsHref({page, field})}>${children || t('configGuide')}</a>`;
}

export function settingsHref({ page, field }) {
  return '#/settings/' + page + (field ? '?field=' + encodeURIComponent(field) : '');
}

// The server's plain explanation of a failure or open question: what happened, why, and how to fix it.
export function Explanation({ explanation, compact = false, label, children }) {
  if (!explanation) return null;
  const { what, detail, causes = [], fix, settings, docs } = explanation;
  const go = settings && html`<a class="button-link" href=${settingsHref(settings)}
    aria-label=${t('goSettings') + ' · ' + settings.label}>${t('goSettings')}</a>`;
  const style = explanation.waiting ? "explanation waiting" : "explanation";
  if (compact) return html`<div class=${style + " compact"}><p>${fix}</p>${go}</div>`;
  return html`<section class=${style} aria-label=${label || t('problemExplanation')}>
    <h3>${t('whatHappened')}</h3><p>${what}</p>${detail && html`<p>${detail}</p>`}
    ${causes.length > 0 && html`<h3>${t('likelyCauses')}</h3><ul>${causes.map(cause => html`<li key=${cause}>${cause}</li>`)}</ul>`}
    <h3>${t('howToFix')}</h3><p>${fix}</p>
    ${(go || docs) && html`<div class="explanation-links">${go}
      ${[docs, explanation.layout].filter(Boolean).map(doc => doc.panel === 'storage_layout'
        ? html`<${StorageLayout} />` : html`<a href=${doc.url} target="_blank" rel="noreferrer">${doc.label}</a>`)}</div>`}
    ${children}
  </section>`;
}

// Codes and identifiers for support and the CLI, kept out of the main text.
export function TechnicalDetails({ rows, children }) {
  const shown = rows.filter(([, value]) => value != null && value !== '');
  return html`<${Disclosure} className="technical" title=${t('technicalDetails')}>
    <dl>${shown.map(([name, value]) => html`<div key=${name}><dt>${name}</dt><dd><code>${String(value)}</code></dd></div>`)}</dl>${children}
  </${Disclosure}>`;
}

// Whole table rows open their item; controls inside the row keep their own action.
export function followRow(event, href) {
  if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  if (event.target.closest('a, button, input, select, textarea, label, summary, details, .inline-info, .rollback-preview')) return;
  if (window.getSelection()?.toString()) return;
  location.hash = href;
}
