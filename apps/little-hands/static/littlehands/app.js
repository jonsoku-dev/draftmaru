/* Submission stays with Django; this only explains an in-flight navigation. */
document.addEventListener('click', function (event) {
  // The second click of a double click would send the form again, and the page would show the answer to the repeat.
  if (event.detail > 1 && event.target.closest('form[data-submit-feedback] button')) event.preventDefault();
});
document.addEventListener('submit', function (event) {
  const form = event.target;
  if (!form.matches('form[data-submit-feedback]') || event.defaultPrevented) return;
  const feedback = form.querySelector('.form-busy');
  if (feedback) feedback.hidden = false;
  form.setAttribute('aria-busy', 'true');
});
window.addEventListener('pageshow', function () {
  document.querySelectorAll('form[aria-busy]').forEach(function (form) {
    form.removeAttribute('aria-busy');
    const feedback = form.querySelector('.form-busy');
    if (feedback) feedback.hidden = true;
  });
});
