/* Shared panel controls never insert native names or errors as markup. */
(() => {
  const locale = document.getElementById('workspace-locale');
  const showLocale = () => {if (locale) locale.value = FlowUI.locale;};
  function status({region, title, body, state, titleText, bodyText = ''}) {
    const container = document.getElementById(region), heading = document.getElementById(title), content = document.getElementById(body);
    if (!container || !heading || !content) throw Error('Missing shared status component');
    container.hidden = false;
    container.dataset.state = state;
    container.setAttribute('aria-busy', String(state === 'busy'));
    for (const [element, value] of [[heading, titleText], [content, bodyText]]) {
      element.removeAttribute('data-i18n');
      element.textContent = value;
    }
    content.hidden = !bodyText;
  }
  locale?.addEventListener('change', () => FlowUI.setLocale(locale.value));
  window.addEventListener('flow:locale', showLocale);
  globalThis.FlowPanel = Object.freeze({status});
  showLocale();
})();
