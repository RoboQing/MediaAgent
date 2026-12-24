import { t, settingsCopy } from '../strings.js';
import { createContext, html, useContext, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { request } from '../api.js';
import { reveal } from '../ui.js';
import { useAction, Feedback, RedirectPrompt } from './fields.js';

// Standalone guide editors share the same dirty registration without joining a batch save.
export const DraftScope = createContext(null);
export const DraftOwner = createContext(null);

export function useDraftView(value, dirty) {
  const lastClean = useRef(value);
  if (!dirty) lastClean.current = value;
  return lastClean.current;
}

// Read the mounted forms at event time so standalone and batch editors share one guard.
export function useDirtyForm(region) {
  const dirty = () => region.current?.querySelector('[data-dirty="true"]');
  useLayoutEffect(() => {
    function unloading(event) {
      event.preventDefault();
      event.returnValue = '';
    }
    let listening = false;
    function sync() {
      const edited = Boolean(dirty());
      if (listening === edited) return;
      listening = edited;
      if (edited) window.addEventListener('beforeunload', unloading);
      else window.removeEventListener('beforeunload', unloading);
    }
    // Includes standalone forms that save themselves outside the page registry.
    const observer = new MutationObserver(sync);
    observer.observe(region.current, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-dirty'] });
    sync();
    return () => { observer.disconnect(); window.removeEventListener('beforeunload', unloading); };
  }, [region]);
  return dirty;
}

function useRegistration(register, entry, dirty, blocked = false, suggested = false) {
  useLayoutEffect(() => {
    if (dirty && register) return register(entry);
  }, [register, Boolean(dirty), blocked, suggested]);
}

// Each mounted editor contributes only its changed fields. Password inputs are read at submit time.
export function useContribution(batch, dirty, collect, reset, blocked = false, form = null, connection = null, suggested = false) {
  const latest = useRef(null);
  latest.current = { collect, reset, blocked, form, connection, suggested, owner: useContext(DraftOwner) };
  const scope = useContext(DraftScope);
  useRegistration(batch?.register || scope?.register, latest, dirty, blocked, suggested);
  return latest;
}

// A folder or library choice belongs to the connection on which it was reviewed.
export function useConnectionDraft(batch, connection) {
  const scope = useContext(DraftScope);
  const registry = batch || scope;
  return registry && [...registry.entries].find(entry => entry.current.connection === connection);
}

// Local actions check before performing a write or changing the selection. A
// server-driven change takes effect on the first clean render with the latest response.
export function useDraftTarget(candidate, identity, batch) {
  const scope = useContext(DraftScope);
  const entries = [...(batch?.entries || []), ...(scope?.entries || [])];
  const displayed = useRef({ candidate, identity });
  const deferred = entries.length > 0 && displayed.current.identity !== identity;
  if (!deferred) displayed.current = { candidate, identity };
  const [refusal, refuse] = useState(null);
  const blocked = refusal && entries.includes(refusal.entry);
  const entry = blocked ? refusal.entry : entries[0];
  const location = blocked ? refusal.location : deferred && 'selector';
  useLayoutEffect(() => {
    if (refusal && !blocked) refuse(null);
  }, [refusal, blocked]);
  function allow(location, except, saving) {
    const entry = entries.find(editor => editor !== except && !saving?.has(editor));
    if (!entry) return true;
    refuse({ location, entry });
    return false;
  }
  return { target: displayed.current.candidate, deferred, allow, location, entry, batch };
}

export function RetargetNotice({ guard, location, writable }) {
  const notice = useRef(null);
  const visible = guard.location === location;
  useLayoutEffect(() => {
    if (visible) notice.current.scrollIntoView({ block: 'center' });
  }, [visible, guard.entry]);
  if (!visible) return null;
  const editor = guard.entry.current;
  const batch = guard.batch?.entries.has(guard.entry) && guard.batch;
  const submitter = editor.form?.current?.querySelector('button[type=submit]');
  function save() {
    if (batch) batch.submit(null, guard.entry);
    else submitter?.click();
  }
  return html`<div ref=${notice} role="alert" class="notice"><strong>${settingsCopy.retargetDraft}</strong>
    <div>${editor.form?.current?.getAttribute('aria-label')}</div>
    <button type="button" disabled=${!writable || (batch ? editor.blocked || batch.action.busy : !submitter || submitter.disabled)} onClick=${save}>${t('save')}</button>
    <button type="button" onClick=${() => editor.reset()}>${settingsCopy.discardDraft}</button></div>`;
}

export function useDraftRegistry() {
  const entries = useRef(new Set());
  const [, update] = useState(0);
  const register = useRef(entry => {
    entries.current.add(entry);
    update(n => n + 1);
    return () => { entries.current.delete(entry); update(n => n + 1); };
  }).current;
  return { register, entries: entries.current, dirty: [...entries.current].some(ref => !ref.current.suggested) };
}

export function usePageDraft(page, data) {
  const { register, entries, dirty } = useDraftRegistry();
  const [confirmation, confirm] = useState(null);
  const action = useAction();
  // Save explicit edits independently of optional Plex suggestions.
  const explicit = [...entries].filter(ref => !ref.current.suggested);
  // A draft awaiting discovery still protects its connection, but has nothing to submit.
  const candidates = (explicit.length ? explicit : [...entries]).filter(ref => ref.current.collect);
  const feedback = useRef(null);
  const save = (ack, only) => {
    const saving = only ? new Set([only]) : new Set(candidates);
    if (!saving.size || [...saving].some(ref => ref.current.blocked)) return;
    return action.run(async signal => {
      const changes = {}, credentials = [], options = {};
      const fields = [...saving].map(ref => ref.current);
      const guards = fields.map(field => field.collect(changes, credentials, options, saving));
      if (guards.includes(false)) return;
      const check = effective => guards.forEach(guard => guard?.(effective));
      try {
        const result = await data.save(expected_revision => request('/api/settings/page',
          { page, changes, credentials, ...options, expected_revision, confirm_redirect: ack }, signal), { check, signal });
        for (const field of fields) field.reset(result.effective);
        confirm(null);
        return [settingsCopy.saved, ...(result.notices || [])].join(" ");
      } catch (error) {
        if (error.redirect) { confirm({ prompt: error.redirect, only }); return; }
        throw error;
      }
    });
  };
  function submit(ack, only = ack && confirmation?.only) {
    if (only && !entries.has(only)) return;
    return save(ack, only);
  }
  // An explicit add can submit a pristine form without enrolling its defaults
  // in the page's ordinary Save or publishing any other drafts.
  async function submitEditor(editor) {
    if (!editor.current.form?.current?.isConnected || action.busy) return;
    await save(null, editor);
    reveal(feedback.current);
  }
  return { register, entries, dirty, blocked: !candidates.length || candidates.some(ref => ref.current.blocked), action, submit,
    submitEditor, feedback, confirmation: confirmation?.prompt, confirm };
}

export function PageSave({ batch, writable }) {
  const { action, submit, confirmation, confirm } = batch;
  const dirty = batch.entries.size > 0;
  return html`<div class="page-save" ref=${batch.feedback} tabindex="-1" data-dirty=${dirty}><span>${dirty ? settingsCopy.hasDraft : settingsCopy.effectiveSettings}</span>
    <${Feedback} action=${action} />
    <button type="button" class="primary" disabled=${!writable || batch.blocked || action.busy}
      onClick=${() => submit(null)}>${t('save')}</button>
    <${RedirectPrompt} busy=${action.busy || !writable} redirect=${{pending: confirmation, clear: () => confirm(null)}} confirm=${submit} /></div>`;
}
