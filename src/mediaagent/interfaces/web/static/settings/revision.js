import { invoke } from '../api.js';
import { settingsCopy } from '../strings.js';

// Each browser tab tracks the configuration revision it has loaded or successfully saved.
let revision;
let effective;
export const getRevision = () => revision;
export const settingsEvents = new EventTarget();

export async function readSettings(load, signal) {
  const before = revision;
  const result = await load();
  if (!signal?.aborted && before === revision) revision = result.revision;
  if (!signal?.aborted && revision === result.revision && (result.data || result.settings)) effective = result.data || result;
  return result;
}

export async function checkedRevision(check, signal, reviewedRevision) {
  const expected = revision;
  if (!expected || reviewedRevision !== undefined && reviewedRevision !== expected) {
    throw {code: 'configuration_changed', message: settingsCopy.reviewChanged};
  }
  if (check) {
    // A receipt can arrive before the rows for its revision.
    if (effective?.revision !== expected) {
      const loaded = await readSettings(() => invoke('settings_show', {}, signal), signal);
      if (loaded.revision !== expected || revision !== expected) {
        throw { code: 'configuration_changed', message: settingsCopy.reviewChanged };
      }
    }
    check(effective);
  }
  return expected;
}

export async function saveSettings(write, reviewedRevision, check, signal) {
  const before = revision;
  let result;
  try {
    result = await write(await checkedRevision(check, signal, reviewedRevision));
  } catch (error) {
    if (!check || !['configuration_changed', 'draft_conflict'].includes(error.code)) throw error;
    const loaded = await readSettings(() => invoke('settings_show', {}, signal), signal);
    check(loaded);
    if (reviewedRevision !== undefined || loaded.revision !== revision ||
        error.code === 'configuration_changed' && loaded.revision === before) {
      if (error.code === 'draft_conflict') throw { code: 'configuration_changed', message: settingsCopy.reviewChanged };
      throw error;
    }
    // The fresh rows passed the original guard. Submit exactly those edits once.
    result = await write(loaded.revision);
  }
  if (result?.revision) {
    revision = result.revision;
    effective = result.effective;
    // Notify once at publication, even if the editor unmounts before its rows reload.
    if (result.keys?.length) settingsEvents.dispatchEvent(new CustomEvent('saved', { detail: result.keys }));
  }
  return result;
}
