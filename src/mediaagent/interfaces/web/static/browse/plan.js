import { PlanInfo } from '../ui.js';
import { html } from '../vendor/htm-preact.module.js';
import { browseReason, t } from '../strings.js';
import { PlanDecision, ReviewStatus, RollbackAction, route, useReview } from '../review-ui.js';
import { call } from './shared.js';

export function BrowsePlan({ tab, id, changed }) {
  const subtitles = tab === 'subtitles';
  const review = useReview(async signal => {
    const plan = await call(subtitles ? 'preview_subtitle_plan' : 'get_plan', { plan_id: id }, signal);
    if (plan.kind !== (subtitles ? 'subtitles' : 'migration')) throw { message: browseReason('not_found') };
    return plan;
  }, changed);
  const plan = review.data;
  const conflicts = Object.values(plan?.destinations || {}).includes('conflict');
  function submit(name) {
    review.run(async signal => {
      try {
        const args = { plan_id: id };
        if (subtitles) args.expected_digest = plan.digest;
        const result = await call(name, args, signal);
        if (name === 'validate_plan') return t('dryValidated');
        if (subtitles) return t(result.copied ? 'subtitleDone' : 'subtitleSame');
        return t('appliedConversion');
      } catch (err) {
        if (err.code === 'target_conflict') await review.reload();
        throw err;
      }
    });
  }
  return html`<section class="panel"><h2>${t('planReview')}<${PlanInfo} /></h2><${ReviewStatus} review=${review} />
    ${plan && html`<h3>${t(subtitles ? 'subtitlePlan' : 'conversionReview')}</h3>
      <p>${t('planId')} <code>${plan.id}</code></p>
      <${PlanDecision} key=${id} plan=${plan} confirmation=${t('checkTargets')} busy=${review.busy} blocked=${conflicts}
        actions=${plan.status !== 'ready' || plan.goal_id || plan.proposals?.length ? [] : subtitles
          ? [{ text: t('applySubs'), run: () => submit('apply_subtitle_plan') }]
          : [{ text: t('dryValidate'), run: () => submit('validate_plan') },
             { text: t('executeConversion'), run: () => submit('apply_plan') }]} />
      ${plan.proposals?.map(use => html`<a href=${route('goals', use.goal_id) + '/' + encodeURIComponent(use.proposal_id)}>
        ${t('goalProposals')} · ${use.proposal_id}</a>`)}
      ${plan.status === 'applied' && html`<p>${t('applied')}</p>`}
      ${!subtitles && ['applied','rolling_back'].includes(plan.status) && html`<${RollbackAction} planId=${id} call=${call} review=${review} />`}`}
  </section>`;
}
