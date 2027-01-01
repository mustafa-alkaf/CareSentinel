import { NAVIGATION } from './navigation';

/**
 * What the browser tab, the bookmark and the screen reader call the current screen.
 *
 * A single-page application changes the view without changing the document, so unless somebody
 * writes the title, every screen is called whatever the first one was. A screen reader announces
 * the document title on navigation, which makes this the one thing a user who cannot see the page
 * hears when they move: "Surveillance, CareSentinel" rather than nothing at all.
 *
 * Most names come from the navigation, so the tab and the sidebar cannot disagree. The rest are
 * screens reached from another screen rather than from the navigation, and are listed here.
 */
export const SUFFIX = 'CareSentinel';

/** Screens not in the navigation, longest path first so a detail route wins over its list. */
const OTHER_SCREENS: [string, string][] = [
  ['/symptom-assessment/results', 'Assessment result'],
  ['/clinical-knowledge/conditions', 'Condition'],
  ['/clinic/patients', 'Patient record'],
  ['/clinic/visits', 'Visit'],
];

const FROM_NAVIGATION: [string, string][] = NAVIGATION.flatMap((section) =>
  section.items.map((item) => [item.path, item.label] as [string, string]),
);

/** The name of the screen at `pathname`, or undefined if nothing is registered for it. */
export function screenName(pathname: string): string | undefined {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname;
  const exact = FROM_NAVIGATION.find(([candidate]) => candidate === path);
  if (exact) return exact[1];
  // A detail screen: /clinic/patients/<id>. Match on the prefix, never on a bare list path,
  // which has already been tried exactly above.
  const nested = [...OTHER_SCREENS, ...FROM_NAVIGATION]
    .filter(([candidate]) => path.startsWith(`${candidate}/`))
    .sort((a, b) => b[0].length - a[0].length)[0];
  return nested?.[1];
}

/** The document title for `pathname`. Always ends in the product name, for a tab strip. */
export function documentTitle(pathname: string): string {
  const name = screenName(pathname);
  return name ? `${name} · ${SUFFIX}` : SUFFIX;
}
