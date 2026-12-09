import { html, useEffect, useRef } from './vendor/htm-preact.module.js';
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

export function Brand() {
  return html`<span class="brand"><i class="brand-mark" aria-hidden="true"></i>${t('product')}</span>`;
}

export function Notice({ message }) {
  return message && html`<p class="notice" role="alert">${message}</p>`;
}

// showModal makes the background inert and supplies Escape and focus restoration.
// Keep Tab on the form even in browsers that cycle from a modal to the address bar.
export function useModal() {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    function cycle(event) {
      if (event.key !== 'Tab') return;
      const controls = dialog.querySelectorAll('button:enabled, input:enabled, a[href]');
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
  const pages = { model: 'models', storage: 'storage', mounts: 'storage', destinations: 'organization',
    permissions: 'automation', automation: 'automation' };
  const page = Object.hasOwn(pages, kind) ? pages[kind] : 'services';
  return html`<a href=${'#/settings/' + page}>${children || t('configGuide')}</a>`;
}
