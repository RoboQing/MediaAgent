import { html, useEffect, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { guideSteps, serviceInfo, serviceName, serverText, settingsCopy, t } from '../strings.js';
import { SettingsChat } from '../chat.js';
import { Notice, reveal } from '../ui.js';
import { ServiceGuide, serviceSummary, statusText } from './service-guide.js';
import { Content, loadSettings, useSettings } from './pages.js';
import { useDirtyForm } from './page-draft.js';
import { Feedback, useAction, useLoad } from './fields.js';

const pages = ['models', 'storage', 'services', 'automation'];

function useServiceCheck(state, enabled) {
  const detection = useLoad(async signal => enabled ?
    { ...await invoke('detect_services', {}, signal), version: state.version } : null, [enabled, state.version], true);
  const report = detection.value;
  const current = report?.version === state.version;
  const stale = current && !state.loading && report.revision !== state.value.data.revision;
  const error = detection.error || (stale && settingsCopy.reviewChanged);
  const ready = current && !state.loading && !state.error && !detection.loading && !error;
  return { ...detection, ready, error };
}

function ApprovalStep({ state, guide, detection, finish }) {
  const { value: report, ready, error: retry } = detection;
  // Keep the last form mounted during a recheck, but only submit a matching report.
  const lastReport = useRef(null);
  if (ready) lastReport.current = report;
  return html`<${Notice} message=${retry} />
    ${retry && html`<button onClick=${state.refresh}>${settingsCopy.reloadSettings}</button>`}
    ${lastReport.current ? html`<${Content} page="automation" guideStep ...${state.value}
      recommend=${!guide.completed} services=${lastReport.current.services} finish=${finish}
      reportRevision=${ready ? report.revision : null} />` :
      !retry && !state.error && html`<p role="status">${settingsCopy.checkingServices}</p>`}`;
}

function GuideReview({ state, dirty, detection, reviewServices, finish }) {
  const action = useAction();
  const { data, status } = state.value;
  const step = status.guide_step;
  if (step < 3) return null;
  const error = action.error || status.storage_error?.message || state.error || detection.error;
  function confirm(skip) {
    action.run(async signal => {
      if (dirty()) throw { message: t('guideDraft') };
      if (step === 3) await reviewServices(skip);
      else await finish({}, data.revision, signal);
    });
  }
  return html`<section class="panel guide-review"><h3>${guideSteps[step - 1][0]}</h3>
    ${detection.ready && detection.value.services.map(row => html`<p>${serviceName(row)}
      ${row.kind === 'qbittorrent' && row.name} · ${statusText(row)}
      ${row.download_path && ' · ' + row.download_path}
      ${row.status !== 'connected' && ' · ' + serverText(serviceInfo[row.kind][2], serviceName(row))}</p>`)}
    ${step === 4 && html`<h4>${t('savedPolicy')}</h4>
      ${status.automation_summary.map(line => html`<p>${line}</p>`)}`}
    <fieldset class="form-actions" disabled=${!detection.ready || action.busy || !!status.storage_error}>
      <button onClick=${() => confirm(false)}>${t(step === 3 ? 'reviewServices' : 'finishSetup')}</button>
      ${step === 3 && html`<button onClick=${() => confirm(true)}>${t('skipServices')}</button>`}
    </fieldset>
    ${error && html`<p role="alert" tabindex="-1" ref=${reveal}>${error}</p>`}
    ${(state.error || detection.error) && html`<button onClick=${state.recheck}>${settingsCopy.reloadSettings}</button>`}
  </section>`;
}

function Steps({ state, guide, update, leaveGuard, onFinished, refreshOverview }) {
  const { guide_ready: done, guide_step, guide_versions } = state.value.status;
  const [step, select] = useState((guide_step ?? 1) - 1);
  const [showSummary, setShowSummary] = useState(false);
  const [pending, setPending] = useState(null);
  const [navigationError, setNavigationError] = useState('');
  const [modelState, setModelState] = useState({issue: settingsCopy.modelInstructions, label: t('guidePending')});
  const modelIssue = modelState.issue;
  const [assisting, setAssisting] = useState(false);
  const detection = useServiceCheck(state, step >= 2 || assisting && guide_step >= 3);
  const heading = useRef(null);
  const previousStep = useRef(step);
  useLayoutEffect(() => {
    if (step !== previousStep.current) {
      heading.current.focus({preventScroll: true});
      heading.current.scrollIntoView({block: 'start'});
      previousStep.current = step;
    }
  }, [step]);
  const [reset, remount] = useState(0);
  useEffect(() => { setNavigationError(''); }, [modelIssue]);
  const region = useRef(null);
  const discardedPlexRevision = useRef(null);
  const action = useAction();
  useEffect(() => {
    if (state.value.data.file.writable && !done.every(Boolean) && !guide.inProgress && !guide.dismissed) {
      update({ inProgress: true }, { expected_revision: guide.revision ?? 0 }).catch(() => setNavigationError(t('progressFailed')));
    }
  }, []);
  const dirty = useDirtyForm(region);
  function canMove(target, discard = false) {
    if (action.busy || state.loading || region.current.querySelector('[aria-busy="true"]')) {
      setPending(null);
      setNavigationError(t('waitSaving'));
      return false;
    }
    setNavigationError('');
    if (dirty() && !discard) {
      setPending(target);
      return false;
    }
    setPending(null);
    return true;
  }
  useLayoutEffect(() => {
    leaveGuard.current = canMove;
    return () => { leaveGuard.current = null; };
  });
  async function saveReview(values, expectedVersions, options = {}) {
    try {
      return await update(values, { expected_versions: expectedVersions, ...options });
    } catch (error) {
      if (error.code === 'configuration_changed') state.refresh();
      throw error;
    }
  }
  async function reviewServices(skippedServices) {
    await saveReview({ skippedServices }, { serviceVersion: guide_versions.serviceVersion });
    state.refresh();
  }
  function move(target, discard = false) {
    if (step === 0 && target === 'next' && modelIssue && !state.loading && !region.current.querySelector('[aria-busy="true"]')) {
      setNavigationError(modelIssue);
      return;
    }
    if (!canMove(target, discard)) return;
    if (discard) {
      if (step === 2) discardedPlexRevision.current = state.value.data.revision;
      remount(n => n + 1);
    }
    if (target.leave) { target.leave(); return; }
    action.run(async () => {
      if (typeof target === 'number' && !(step === 2 && target > step)) { select(target); return; }
      if (target === 'later') {
        if (!done.every(Boolean)) {
          await update({ inProgress: true, dismissed: false }, { expected_revision: guide.revision ?? 0 });
        }
        location.hash = '/workbench';
        return;
      }
      if (step === 0 && !done[0]) throw { message: modelIssue || settingsCopy.modelInstructions };
      if (step === 1 && !done[1]) throw { message: t('saveWritableFolder') };
      if (step === 2) {
        if (state.value.status.storage_error) throw { message: state.value.status.storage_error.message };
        setShowSummary(target !== 'skip');
        // Only the Plex form can confirm its suggestions. Navigation records guide progress.
        await reviewServices(target === 'skip');
      }
      select(step + 1);
    });
  }
  async function finish(automation, revision, signal) {
    const latest = await loadSettings(signal, true);
    if (latest.revision !== revision) {
      throw { code: 'configuration_changed', message: settingsCopy.reviewChanged };
    }
    if (!latest.status.guide_ready.slice(0, 3).every(Boolean)) {
      state.refresh(); throw { message: t('reviewSetup') };
    }
    if (latest.status.guide_versions.automationVersion !== guide_versions.automationVersion) {
      state.refresh(); throw { message: settingsCopy.guidePolicyChanged };
    }
    const check = await invoke('settings_check', {}, signal);
    if (!check.valid) throw { message: settingsCopy.guideConfigInvalid };
    const saved = await saveReview({ completed: true, dismissed: true, inProgress: false }, state.value.status.guide_versions,
      { automation, settings_revision: revision });
    onFinished(saved.downloadStatus);
    location.hash = '/workbench';
    return saved;
  }
  function saveDraft() {
    setPending(null);
    const form = dirty();
    if (!form) return;
    const save = form.querySelector('button[type="submit"], button:not([type])');
    if (form.tagName === 'FORM' && save && !save.matches(':disabled')) {
      form.requestSubmit(save);
    } else {
      form.scrollIntoView({ block: 'center' });
      form.querySelector('input, button')?.focus();
    }
  }
  return html`<div class="page-heading"><h1 tabindex="-1">${settingsCopy.firstRun}</h1>
    ${done[0] && html`<${SettingsChat} topic="guide" available refresh=${state.recheck} onTurn=${state.refresh} refreshOverview=${refreshOverview}
      onOpen=${setAssisting} actions=${html`<${GuideReview} ...${{state, dirty, detection, reviewServices, finish}} />`} />`}
    <a href="#/workbench" onClick=${event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); move('later');
    }}>${settingsCopy.later}</a></div>
    <div class="split-layout"><ol class="guide-steps" aria-label=${t('guideSteps')}>
    ${guideSteps.map(([name], index) => html`<li><button aria-current=${index === step ? 'step' : undefined}
      onClick=${() => move(index)}>${index + 1}. ${name}<small>${index === 0 && step === 0 ? modelState.label : t(done[index] ? 'guideReady' : 'guidePending')}</small></button></li>`)}
    </ol><section class="panel settings-detail guide-step"><h2 ref=${heading} class="guide-step-heading" tabindex="-1">${guideSteps[step][0]}</h2>
      ${![0, 3].includes(step) && html`<p>${guideSteps[step][1]}</p>`}
      ${step >= 2 && html`<small>${t('scrapeHint')}</small>`}
      ${step === 3 && showSummary && html`<p role="status">${serviceSummary(state.value.data, detection.value)}</p>`}
      <fieldset ref=${region} class="page-editors" disabled=${state.saving}>${step === 2 ? html`<${ServiceGuide} key=${reset} ...${state.value}
        refresh=${state.recheck} version=${state.version} detection=${detection} discardedPlexRevision=${discardedPlexRevision.current} />` : step === 3 ?
        html`<${ApprovalStep} key=${reset} state=${state} guide=${guide} detection=${detection} finish=${finish} />` :
        html`<${Content} guideStep onModelIssue=${setModelState} key=${step + '-' + reset} page=${pages[step]} ...${state.value}
          refresh=${state.refresh} version=${state.version} />`}</fieldset>
      ${pending !== null && html`<div role="group" tabindex="-1" ref=${reveal} aria-label=${settingsCopy.discardTitle}><p>${t('unsavedStep')}</p>
        <button onClick=${saveDraft}>${t('returnAndSave')}</button>
        <button onClick=${() => move(pending, true)}>${settingsCopy.discardAndContinue}</button>
        <button onClick=${() => setPending(null)}>${t('cancel')}</button></div>`}
      <div class="form-actions"><button disabled=${step === 0} onClick=${() => move(step - 1)}>${settingsCopy.back}</button>
        ${step === 2 && html`<button disabled=${action.busy || state.loading} onClick=${() => move('skip')}>${t('skipServices')}</button>`}
        ${step < 3 && html`<button class="primary" disabled=${action.busy || state.loading} onClick=${() => move('next')}>
          ${step === 2 ? t('continueSetup') : settingsCopy.next}</button>`}</div>
      <${Feedback} action=${{ ...action, error: navigationError || action.error }} />
    </section></div>`;
}

export function SetupPage({ guide, update, leaveGuard, connectionsChanged, onFinished, refreshOverview }) {
  const state = useSettings(true, true, connectionsChanged);
  return html`<${Notice} message=${state.error} />
    ${state.error && html`<button onClick=${state.refresh}>${t('reloadGuide')}</button>`}
    ${state.value ? html`<${Steps} onFinished=${onFinished} refreshOverview=${refreshOverview} state=${state} guide=${guide} update=${update} leaveGuard=${leaveGuard} />` : html`<p role="status">${t('loading')}</p>`}`;
}
