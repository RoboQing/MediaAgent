import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke, request } from '../api.js';
import { browseReason, locale, t } from '../strings.js';

export const pageSize = 25;
export const browsePath = (tab, organized) => (organized ? 'workbench/organize/' : 'workbench/browse/') + tab;
export const planPath = (tab, id) => '#/' + browsePath(tab, location.hash.startsWith('#/workbench/organize/')) + '/' + encodeURIComponent(id);

async function localized(promise) {
  try { return await promise; }
  catch (failure) {
    if (failure.explanation) throw failure;
    throw { code: failure.code, message: browseReason(failure.code) };
  }
}
export const call = (name, args, signal) => localized(invoke(name, args, signal));

export function size(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return t('missing');
  if (bytes < 1024) return t('byteCount')(bytes);
  const units = ['KiB', 'MiB', 'GiB', 'TiB'];
  const order = Math.min(units.length, Math.floor(Math.log2(bytes) / 10));
  return (bytes / 1024 ** order).toLocaleString(locale, { maximumFractionDigits: 2 }) + ' ' + units[order - 1];
}

export function Pager({ page, move, more, busy, pending }) {
  if (!page && !more && pending !== 'newer') return null;
  return html`<div class="review-actions"><button disabled=${busy || !page} onClick=${() => move(page - 1)}>${t(pending === 'newer' ? 'loading' : 'newer')}</button>
    <button disabled=${busy || !more} onClick=${() => move(page + 1)}>${t(pending === 'older' ? 'loading' : 'older')}</button></div>`;
}

export function UploadForm({ review, limit, accept, onUploadStart }) {
  const [file, choose] = useState(null);
  const oversized = file && file.size > limit;
  function submit(event) {
    event.preventDefault();
    if (!file || oversized) return;
    const form = event.currentTarget;
    review.run(async signal => {
      const onUpload = onUploadStart?.();
      const ref = await localized(request('/api/uploads?name=' + encodeURIComponent(file.name), file, signal));
      signal.throwIfAborted();
      onUpload?.(ref);
      choose(null);
      form.reset();
      return t('uploaded');
    });
  }
  return html`<form onSubmit=${submit}><p>${t('uploadLimit')} · ${size(limit)}</p>
    <label class="field">${t('uploadFile')}<input type="file" accept=${accept} disabled=${review.busy}
      onChange=${e => choose(e.currentTarget.files[0] || null)} /></label>
    ${oversized && html`<p role="alert">${browseReason('upload_too_large')}</p>`}
    <button disabled=${review.busy || !file || oversized}>${t('uploadAction')}</button></form>`;
}
