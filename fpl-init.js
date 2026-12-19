/* Pre-paint FPL mood tint hydration.
 * Validates any cached RGB value strictly before applying it to :root so
 * stored values can never inject HTML/CSS and never override later updates.
 */
(function () {
  'use strict';

  var RGB_PATTERN = /^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$/;

  function parseSafeRgb(value) {
    if (typeof value !== 'string') return null;
    var match = RGB_PATTERN.exec(value.trim());
    if (!match) return null;
    var r = parseInt(match[1], 10);
    var g = parseInt(match[2], 10);
    var b = parseInt(match[3], 10);
    if (r > 255 || g > 255 || b > 255) return null;
    return 'rgb(' + r + ',' + g + ',' + b + ')';
  }

  try {
    var cached = sessionStorage.getItem('fpl_bg_color') || localStorage.getItem('fpl_bg_color');
    var safeColor = parseSafeRgb(cached);
    if (safeColor) {
      document.documentElement.style.setProperty('--fpl-bg', safeColor);
    }
  } catch (e) {
    // Storage unavailable (e.g., private browsing or blocked storage)
  }
})();
