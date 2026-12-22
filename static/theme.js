// Runs in <head> so the right theme is set before the page paints.
(function () {
  var root = document.documentElement;
  function system() { return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'; }
  var saved = null;
  try { saved = localStorage.getItem('lf-theme'); } catch (e) {}
  root.dataset.theme = saved === 'dark' || saved === 'light' ? saved : system();
  document.addEventListener('click', function (e) {
    var button = e.target.closest('#theme-toggle');
    if (!button) return;
    var next = root.dataset.theme === 'dark' ? 'light' : 'dark';
    root.dataset.theme = next;
    try { localStorage.setItem('lf-theme', next); } catch (err) {}
  });
})();
