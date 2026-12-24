import { PlanInfo } from '../ui.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { t } from '../strings.js';
import { ReviewStatus, Rows, route, useReview } from '../review-ui.js';
import { call, Pager, pageSize, planPath, size, UploadForm } from './shared.js';

function age(seconds) {
  for (const [unit, count] of [['day', 86400], ['hour', 3600], ['minute', 60], ['seconds', 1]]) {
    if (seconds >= count || count === 1) return t('duration')(Math.floor(seconds / count), unit);
  }
}

function Uses({ uses, firstPlan }) {
  if (!uses.length) return t('unused');
  return html`<ul>${uses.map(use => html`<li>${use.kind === 'chat'
    ? html`<a href=${'#/chat/' + encodeURIComponent(use.id.split(':')[0])}>${t('chatTurn')} · ${use.id}</a>`
    : use.goal_id ? html`<a href=${route('goals', use.goal_id) + '/' + encodeURIComponent(use.proposal_id)}>
        ${t('goalProposals')} · ${use.proposal_id}</a>`
    : html`<a href=${planPath('subtitles', use.id)}>${t('subtitlePlan')} · ${use.id}</a>${use === firstPlan && html`<${PlanInfo} />`}`}</li>`)}</ul>`;
}

function UploadPage({ page, move }) {
  const [chosen, select] = useState(null);
  const [inspection, inspect] = useState(null);
  const review = useReview(signal => call('list_uploads', { limit: pageSize, offset: page * pageSize }, signal));
  const data = review.data;
  const firstPlan = data?.items.flatMap(item => item.uses).find(use => use.kind !== 'chat' && !use.goal_id);
  function remove(item) {
    review.run(async signal => {
      try {
        await call('discard_upload', { path: item.path, identity: item.identity }, signal);
      } catch (err) {
        select(null);
        if (err.code === 'source_changed') {
          await review.reload();
          throw { message: t('staleAttachment') };
        }
        throw err;
      }
      select(null);
      inspect(null);
      if (page && data.items.length === 1) move(page - 1);
      return t('discarded');
    });
  }
  function show(item) {
    review.run(async signal => {
      const [result] = await call('inspect_uploads', { files: [{ root: 'uploads', path: item.path }] }, signal);
      inspect({ ...result, name: item.name });
    });
  }
  return html`<section class="panel"><h2>${t('attachments')}</h2><${ReviewStatus} review=${review} />
    ${data && html`<${UploadForm} review=${review} limit=${data.max_file_bytes} />
      <${Rows} columns=${['browseName','browseSize','stagedAge','usedBy','action']} caption=${t('attachments')}
        rows=${data.items.map(item => ({ key: item.path, cells: [item.name, size(item.size), age(item.age_seconds),
          html`<${Uses} uses=${item.uses} firstPlan=${firstPlan} />`, html`<div class="review-actions"><button disabled=${review.busy}
          onClick=${() => show(item)}>${t('inspectUpload')}</button><button disabled=${review.busy}
          onClick=${() => select(item)}>${t('removeFile')}</button></div>`] }))} />
      <${Pager} page=${page} move=${move} busy=${review.busy} more=${(page + 1) * pageSize < data.total} />`}
    ${chosen && html`<section><h3>${t('confirmRemove')}</h3><p>${chosen.name}</p><button disabled=${review.busy}
      onClick=${() => remove(chosen)}>${t('confirmRemove')}</button> <button disabled=${review.busy}
      onClick=${() => select(null)}>${t('cancel')}</button></section>`}
    ${inspection && html`<section><h3>${inspection.name}</h3><p>${size(inspection.size)}</p>
      ${inspection.preview != null && html`<pre>${inspection.preview}</pre>`}
      ${inspection.members && html`<ul>${inspection.members.map(row => html`<li>${row.member} · ${size(row.size)}</li>`)}</ul>`}</section>`}
  </section>`;
}

export function Attachments() {
  const [page, move] = useState(0);
  return html`<${UploadPage} key=${page} page=${page} move=${move} />`;
}
