import { describe, expect, it } from 'vitest';
import { CONTRAST_FIXES, raiseThemeContrast } from '../theme-contrast';
import { documentTitle, screenName } from '../src/app/title';

/**
 * The parts of the accessibility work that are decisions rather than rendering: what a screen is
 * called, and which colours the theme is not allowed to keep. The rendered result is checked by
 * `tests/e2e/accessibility.spec.ts`, which runs axe-core against every screen in a real browser.
 */

describe('what a screen is called', () => {
  it('names a screen from the navigation, so the tab and the sidebar cannot disagree', () => {
    expect(documentTitle('/surveillance')).toBe('Surveillance · CareSentinel');
    expect(documentTitle('/clinic/queue')).toBe("Today's queue · CareSentinel");
  });

  it('names a detail screen after what it shows, not after the list it came from', () => {
    expect(screenName('/clinic/patients/8a1f')).toBe('Patient record');
    expect(screenName('/clinic/patients')).toBe('Patients');
    expect(screenName('/clinic/visits/7c2d')).toBe('Visit');
    expect(screenName('/symptom-assessment/results/abc')).toBe('Assessment result');
    expect(screenName('/clinical-knowledge/conditions/flu')).toBe('Condition');
    expect(screenName('/clinical-knowledge/conditions')).toBe('Conditions');
  });

  it('falls back to the product alone rather than inventing a name', () => {
    expect(documentTitle('/nowhere')).toBe('CareSentinel');
    expect(screenName('/nowhere')).toBeUndefined();
  });

  it('ignores a trailing slash, which the router treats as the same screen', () => {
    expect(documentTitle('/roadmap/')).toBe('Roadmap · CareSentinel');
    expect(documentTitle('/')).toBe('CareSentinel');
  });
});

describe('the theme colours that fail WCAG AA', () => {
  const contrast = (foreground: string, background: string) => {
    const channel = (value: number) =>
      value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    const luminance = (hex: string) => {
      const digits = hex.replace('#', '');
      const [r, g, b] = [0, 2, 4].map((at) =>
        channel(parseInt(digits.slice(at, at + 2), 16) / 255),
      );
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const [lighter, darker] = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
    return (lighter + 0.05) / (darker + 0.05);
  };

  it('agrees with the published ratio for a pair nobody disputes', () => {
    // Black on white is exactly 21:1, which is how this calculation is checked rather than trusted.
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
    expect(contrast('#767676', '#ffffff')).toBeGreaterThan(4.5); // the classic AA grey
    expect(contrast('#777777', '#ffffff')).toBeLessThan(4.5);
  });

  it('replaces every colour with one that carries white text at AA', () => {
    // Each of these is used by the theme as a solid background behind white text, as text on a
    // pale tint, or both. The replacement has to clear 4.5:1 against white either way round.
    for (const [failing, replacement] of Object.entries(CONTRAST_FIXES)) {
      expect(contrast(failing, '#ffffff'), `${failing} was not a failure`).toBeLessThan(4.5);
      expect(contrast(replacement, '#ffffff'), `${failing} -> ${replacement}`).toBeGreaterThan(4.5);
    }
  });

  it('rewrites the theme wherever the colour appears, whatever its case', () => {
    const css = '.p-button{background:#14B8A6;border:1px solid #14b8a6}.x{color:#0EA5E9}';
    const fixed = raiseThemeContrast(css);
    expect(fixed).toBe('.p-button{background:#0f766e;border:1px solid #0f766e}.x{color:#0369a1}');
    expect(fixed).not.toMatch(/14b8a6/i);
  });

  it('leaves a stylesheet that uses none of them exactly as it is', () => {
    const css = '.safe{color:#18333a;background:#ffffff}';
    expect(raiseThemeContrast(css)).toBe(css);
  });
});
