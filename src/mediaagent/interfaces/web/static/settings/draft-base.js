import { createContext, html, useContext, useRef } from '../vendor/htm-preact.module.js';
import { categoryText, correctionTitle, fieldLabels, optionLabels, settingsCopy, t } from '../strings.js';
import { categoriesKey, correctionsKey, ignoreKey, preferenceDependencies } from './policy.js';

export const SettingsRows = createContext({});
export const ReferencedTables = createContext(null);

// Rows are immutable snapshots from settings_show. Keep the last clean snapshot while
// editing, including for dynamic keys that do not exist until a form is submitted.
export function useDraftBase(dirty, discard, displayedRows) {
  const context = useContext(SettingsRows);
  const rows = displayedRows || context;
  const references = useContext(ReferencedTables);
  const base = useRef(rows);
  const baseReferences = useRef(references);
  if (!dirty) {
    base.current = rows;
    baseReferences.current = references;
  }

  function accept(keys, current) {
    base.current = { ...base.current };
    for (const key of keys) {
      if (Object.hasOwn(current, key)) base.current[key] = current[key];
      else delete base.current[key];
    }
  }
  function guard(edits, { keys = Object.keys(edits), tables = [], bound = [], creating = [] } = {}) {
    const submittedBase = base.current;
    const referenced = baseReferences.current?.(edits, submittedBase) || [];
    return effective => {
      const current = effective.settings;
      const allKeys = [...new Set([...Object.keys(submittedBase), ...Object.keys(current)])];
      const scope = new Set([...tables, ...referenced, ...preferenceDependencies(keys)]);
      for (const key of [...keys, ...bound]) {
        const row = submittedBase[key] || current[key];
        // Dynamic rows may first appear on save. Their parent is the owning table.
        const wholeTable = !row && allKeys.some(path => inTable(path, key));
        scope.add(row?.table || (wholeTable ? key : parentTable(key)));
      }
      const owners = [...scope];
      const changed = [];
      let collision = false;
      for (const key of allKeys) {
        if (current[key] && creating.some(table => inTable(key, table))) {
          collision = true;
          changed.push(key);
        } else if (owners.some(table => inTable(key, table)) && !sameSetting(submittedBase[key], current[key])) {
          changed.push(key);
        }
      }
      if (changed.length) {
        const reenter = changed.some(key => bound.includes(key));
        throw { code: 'draft_conflict', message: settingsCopy.draftConflict, changed, current, edits,
          reason: collision ? settingsCopy.instanceExists : reenter && settingsCopy.reenterCredential,
          keep: collision || reenter ? null : () => accept(changed, current), discard: () => discard(effective) };
      }
    };
  }
  return { guard, rows: base.current, accept: key => accept([key], rows) };
}

function inTable(key, table) {
  return key === table || key.startsWith(table + '.');
}

// Catalog paths use bare segments or JSON-quoted TOML keys.
function parentTable(key) {
  return key.replace(/\.(?:"(?:\\.|[^"\\])*"|[\w-]+)$/, '');
}

function sameSetting(left, right) {
  if (!left || !right) return left === right;
  return left.default === right.default && left.status === right.status && left.updated === right.updated &&
    left.reference_id === right.reference_id && left.override === right.override && equalValue(left.value, right.value);
}

// Order matters for list entries, but TOML table keys have no significant order.
export function equalValue(left, right) {
  if (left === right) return true;
  if (!left || !right || typeof left !== 'object' || typeof right !== 'object' ||
      Array.isArray(left) !== Array.isArray(right)) return false;
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length && keys.every(key =>
    Object.hasOwn(right, key) && equalValue(left[key], right[key]));
}

// Only the keys whose values this operation changes belong to its draft.
export function changedValues(previous, next) {
  return Object.fromEntries(Object.entries(next).filter(([key, value]) => !equalValue(previous[key], value)));
}

export function displaySetting(key, value, fallback) {
  if (key === categoriesKey && (value === null || Array.isArray(value))) {
    return value?.map(rule => `${categoryText(rule)} → ${rule.library}`).join('\n') || t('categories').empty;
  }
  if (value === null && (key === 'preferences.movie' || key === 'preferences.tv')) return settingsCopy.defaultValue;
  if (key === correctionsKey && (value === null || Array.isArray(value))) {
    return value?.map(rule => `${rule.source}/${rule.pattern} → ${correctionTitle(rule)}`).join('\n') || t('corrections').empty;
  }
  if (key === ignoreKey) {
    if (value === null) return settingsCopy.defaultValue;
    if (Array.isArray(value)) {
      const copy = t('ignore');
      return value.map(rule => rule.value == null ? copy[rule.kind][0] :
        [copy[rule.kind], rule.value, rule.source || copy.anySource].join(' · ')).join(t('listSeparator')) || copy.none;
    }
  }
  if (fallback != null) return fallback;
  if (value == null) return settingsCopy.unset;
  if (typeof value === 'boolean') return optionLabels[value];
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
}

export function DraftReview({ conflict, close }) {
  if (!conflict) return null;
  function resolve(choice) {
    conflict[choice]();
    close?.();
  }
  return html`<section class="notice draft-review" role="alert">
    <strong>${settingsCopy.draftConflict}</strong>
    ${conflict.changed.map(key => {
      const row = conflict.current[key];
      const value = row?.credential ? (row.status === 'missing' ? settingsCopy.unset : settingsCopy.set) : row?.value;
      return html`<section><strong>${fieldLabels[key] || fieldLabels[key.split('.').at(-1)] || key}</strong>
        <dl><div><dt>${settingsCopy.currentSettings}</dt><dd><pre>${displaySetting(key, value)}</pre></dd></div>
        ${!row?.credential && Object.hasOwn(conflict.edits, key) && html`<div><dt>${settingsCopy.submittedDraft}</dt>
          <dd><pre>${displaySetting(key, conflict.edits[key] ?? settingsCopy.reset)}</pre></dd></div>`}</dl></section>`;
    })}
    ${conflict.reason && html`<p>${conflict.reason}</p>`}
    ${conflict.keep && html`<button type="button" onClick=${() => resolve('keep')}>${settingsCopy.keepReviewedDraft}</button>`}
    <button type="button" onClick=${() => resolve('discard')}>${settingsCopy.useCurrentSettings}</button>
  </section>`;
}
