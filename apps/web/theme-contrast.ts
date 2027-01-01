/**
 * Raise the contrast of the PrimeReact theme at build time.
 *
 * The accessibility audit (`tests/e2e/accessibility.spec.ts`) found that **every** status colour
 * in `lara-light-teal` fails WCAG AA for small text: white on the primary teal is 2.5:1, white on
 * the info blue 2.8:1, the warning message text 2.8:1, and so on, where 4.5:1 is required. This is
 * the theme as shipped, not something this application did — but it is what a user gets, so it is
 * this application's problem.
 *
 * Overriding it in a stylesheet is not possible in any honest way: the theme compiles its palette
 * to 87 literal occurrences of the primary colour alone, across backgrounds, borders, text, fills
 * and strokes, so an override layer would be a guess about which components happen to be on screen.
 * Replacing the colours in the theme's own text covers all of them at once, including the ones no
 * screen has reached yet.
 *
 * Each replacement moves one step darker on the same hue ramp, so the design is recognisably the
 * same and the worst pair on each colour clears 4.5:1 with room to spare. Every one of these
 * colours is used by the theme either as text or as a solid background behind white text, and
 * never as a pale background behind dark text (checked across the compiled stylesheet), so
 * darkening improves every pair it touches and worsens none.
 */

/** `from` → `to`, where `from` is a colour the theme uses and `to` is its accessible replacement. */
export const CONTRAST_FIXES: Readonly<Record<string, string>> = {
  // Primary: white on teal-500 is 2.49:1. On teal-700 it is 5.47:1, and teal-700 as text on
  // white is the same 5.47:1 — which fixes links and text buttons in the same move.
  '#14b8a6': '#0f766e',
  // Tag and badge backgrounds behind white text.
  '#0ea5e9': '#0369a1', // info:    2.77 -> 5.93
  '#22c55e': '#15803d', // success: 2.28 -> 5.02
  '#f97316': '#b45309', // warning: 2.80 -> 5.02
  '#ef4444': '#b91c1c', // danger:  3.76 -> 6.47
  // Message text on its own pale tint, which the theme leaves as it is.
  '#3b82f6': '#1d4ed8', // info:    3.22 -> 5.86
  '#1ea97c': '#047857', // success: 2.78 -> 5.09
  '#cc8925': '#8a5a00', // warn:    2.76 -> 5.59
  '#ff5757': '#b91c1c', // error:   2.83 -> 5.88
};

/** The theme stylesheet this applies to. Narrow on purpose: it must not rewrite our own CSS. */
export const THEME_STYLESHEET = 'primereact/resources/themes/lara-light-teal/theme.css';

/** Substitute every failing colour. Case-insensitive, because CSS hex colours are. */
export function raiseThemeContrast(css: string): string {
  return Object.entries(CONTRAST_FIXES).reduce(
    (current, [from, to]) => current.replaceAll(new RegExp(from, 'gi'), to),
    css,
  );
}

/** A Vite plugin applying the substitution to the theme as it is loaded. */
export function accessibleTheme() {
  return {
    name: 'caresentinel:accessible-theme',
    enforce: 'pre' as const,
    transform(code: string, id: string) {
      if (!id.includes('lara-light-teal/theme.css')) return null;
      return { code: raiseThemeContrast(code), map: null };
    },
  };
}
