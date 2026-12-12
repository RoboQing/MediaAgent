import { html } from '../vendor/htm-preact.module.js';
import { t } from '../strings.js';
import { Downloads } from './downloads.js';
import { Library } from './library.js';
import { Subtitles } from './subtitles.js';
import { Attachments } from './attachments.js';
import { BrowsePlan } from './plan.js';
import { browsePath } from './shared.js';

const pages = { downloads: Downloads, library: Library, subtitles: Subtitles, attachments: Attachments };
export function browseRoute(tab, plan, organized = false) {
  const page = Object.hasOwn(pages, tab) ? tab : 'downloads';
  const detail = ['library', 'subtitles'].includes(page) && /^[a-f0-9]{32}$/.test(plan) ? '/' + plan : '';
  return browsePath(page, organized) + detail;
}

export function Browse({ tab, plan, changed, organized }) {
  const Page = pages[tab];
  return html`<div class="browse-page"><nav class="review-links" aria-label=${t('browseTabs')}>${Object.keys(pages).map(key =>
    html`<a href=${'#/' + browsePath(key, organized)} aria-current=${key === tab ? 'page' : undefined}>${t(key)}</a>`)}</nav>
    ${plan ? html`<${BrowsePlan} tab=${tab} id=${plan} changed=${changed} />` : html`<${Page} changed=${changed} />`}</div>`;
}
