import { html, useState } from '../vendor/htm-preact.module.js';
import { languages, settingsCopy } from '../strings.js';

export function Language({ field, title, value, disabled, onChange }) {
  const [custom, setCustom] = useState(false);
  const other = custom || Boolean(value && !Object.hasOwn(languages, value));
  return html`<div class="field" data-key=${field}><label>${title}<select aria-label=${title}
    value=${other ? 'other' : value} disabled=${disabled} onChange=${e => {
      const next = e.target.value;
      setCustom(next === 'other');
      onChange(next === 'other' ? '' : next);
    }}>
    <option value="">${settingsCopy.defaultLanguage}</option>${Object.entries(languages).map(([code, name]) =>
      html`<option value=${code}>${name}</option>`)}<option value="other">${settingsCopy.otherLanguage}</option></select></label>
    ${other && html`<input aria-label=${title + settingsCopy.languageCodeSuffix} required disabled=${disabled}
      pattern="[a-z]{2}(-[A-Z]{2})?" placeholder=${settingsCopy.languageExample} value=${value}
      onInput=${e => onChange(e.target.value)} />`}</div>`;
}
