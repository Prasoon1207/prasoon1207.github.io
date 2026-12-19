/* Tints the page background based on how my FPL team is doing.
 * fpl.json is refreshed by a scheduled GitHub Action; score is in [-1, 1]
 * (green = beating the gameweek's global average, red = below it).
 */
(function () {
  'use strict';

  var GREEN = [46, 160, 67];
  var RED = [207, 34, 46];

  function resolveJsonPath() {
    var scriptEl = document.currentScript;
    if (scriptEl) {
      var configured = scriptEl.getAttribute('data-fpl-json');
      if (configured) return configured;
    }
    return window.location.pathname.indexOf('/post/') !== -1 ? '../fpl.json' : 'fpl.json';
  }

  function isFiniteNumber(value) {
    return typeof value === 'number' && Number.isFinite(value);
  }

  var jsonPath = resolveJsonPath();

  fetch(jsonPath, { cache: 'no-store' })
    .then(function (response) {
      if (!response.ok) {
        throw new Error('Failed to load FPL data: HTTP ' + response.status);
      }
      return response.json();
    })
    .then(function (data) {
      if (!data || typeof data !== 'object' || !isFiniteNumber(data.score)) {
        return;
      }

      var score = Math.max(-1, Math.min(1, data.score));
      var tint = score >= 0 ? GREEN : RED;
      // A small floor so a typical 5-point miss/beat is actually visible,
      // without turning a blowout gameweek into a solid red/green wall.
      var alpha = Math.abs(score) < 0.02 ? 0 : Math.min(0.42, 0.14 + Math.abs(score) * 0.32);
      var mix = tint.map(function (c) {
        return Math.max(0, Math.min(255, Math.round(255 * (1 - alpha) + c * alpha)));
      });
      var color = 'rgb(' + mix.join(',') + ')';

      document.documentElement.style.setProperty('--fpl-bg', color);

      try {
        sessionStorage.setItem('fpl_bg_color', color);
        localStorage.setItem('fpl_bg_color', color);
      } catch (e) {
        // Storage unavailable
      }

      var note = document.getElementById('fpl-mood-note');
      if (
        note &&
        isFiniteNumber(data.event) &&
        isFiniteNumber(data.points) &&
        isFiniteNumber(data.average)
      ) {
        note.textContent =
          'This page is tinted by my FPL mood \u2014 GW' + data.event +
          ': ' + data.points + ' pts vs a global average of ' + data.average + '.';
      }
    })
    .catch(function () {
      /* No data or network error: keep default background */
    });
})();
