import settingsCatalog from '../settings-catalog.json' with { type: 'json' };
export const sections = settingsCatalog.sections;
export const ignoreKey = 'preferences.ignore';
export const correctionsKey = 'preferences.corrections';
export const categoriesKey = 'preferences.categories';

// A source can keep its name while pointing at a different directory.
export function preferenceDependencies(keys) {
  const sources = ['sources', 'pathspace', 'mount_markers'];
  if (keys.includes('preferences.movie') || keys.includes('preferences.tv')) return [...sources, 'library', categoriesKey];
  if (keys.includes(categoriesKey)) return [...sources, 'library'];
  if (keys.includes(ignoreKey)) return [...sources, 'plugins.filters', 'plugins.installed'];
  return keys.includes(correctionsKey) ? sources : [];
}

export function matchesPage(page, key) {
  const matches = prefix => key === prefix || key.startsWith(prefix + '.');
  const exact = Object.values(sections).some(prefixes => prefixes.includes(key));
  return Object.hasOwn(sections, page) && sections[page].some(prefix => exact ? prefix === key : matches(prefix));
}
