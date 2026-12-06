/* Dark mode toggle for newrivergenealogy.org.
   Load in <head> AFTER css.css:  <script src="darkmode.js"></script>
   (family/article pages one folder down use ../darkmode.js) */
(function () {
  var root = document.documentElement;
  var saved = localStorage.getItem('theme');               // 'dark', 'light', or null
  var systemDark = window.matchMedia &&
                   window.matchMedia('(prefers-color-scheme: dark)').matches;

  // Apply immediately (before the page draws) to avoid a white flash
  if (saved === 'dark' || (!saved && systemDark)) root.classList.add('dark');

  document.addEventListener('DOMContentLoaded', function () {
    var btn = document.createElement('button');
    btn.id = 'theme-toggle';
    btn.type = 'button';
    function label() {
      btn.textContent = root.classList.contains('dark') ? 'Light mode' : 'Dark mode';
    }
    label();
    btn.addEventListener('click', function () {
      root.classList.toggle('dark');
      localStorage.setItem('theme', root.classList.contains('dark') ? 'dark' : 'light');
      label();
    });
    document.body.appendChild(btn);
  });
})();
