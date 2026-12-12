import settingsCatalog from '../settings-catalog.json' with { type: 'json' };
export const sections = settingsCatalog.sections;

export function matchesPage(page, key) {
  const matches = prefix => key === prefix || key.startsWith(prefix + '.');
  const exact = Object.values(sections).some(prefixes => prefixes.includes(key));
  return Object.hasOwn(sections, page) && sections[page].some(prefix => exact ? prefix === key : matches(prefix));
}
