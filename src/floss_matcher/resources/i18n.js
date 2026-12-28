// Words for the page's scripts. t('key', {n: 2}) reads resources/locales; a plural entry is chosen by n.
window.t = (key, values = {}) => {
  let text = window.__T[key] ?? key;
  if (typeof text === 'object') text = text[new Intl.PluralRules(window.__LANG).select(values.n)] ?? text.other;
  return text.replace(/\{(\w+)\}/g, (whole, name) => name in values ? values[name] : whole);
};
