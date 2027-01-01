/**
 * Corrections to PrimeReact's own markup, applied once for every instance of each component.
 *
 * These come from the automated accessibility audit (`tests/e2e/accessibility.spec.ts`). They are
 * not mistakes in this application's code: they are in the library's rendered DOM, which is why
 * they are fixed here, in one place, through PrimeReact's passthrough (`pt`) API, rather than at
 * each of the twenty-odd call sites — where the next new one would be missed.
 *
 * Each entry says what the audit found and why this is the right answer rather than a silencing.
 */
export const ACCESSIBILITY_PT = {
  dropdown: {
    // A dropdown renders a hidden native <select> so a browser can submit and restore it. The
    // select carries no label, so axe reports a nameless form control (`select-name`, critical).
    // Marking it `aria-hidden` alone is not enough and is itself a violation — a hidden element
    // must not contain anything focusable, and a <select> always is (`aria-hidden-focus`). It is
    // taken out of the layout instead, which removes it from the tree and from the tab order
    // together. Nothing here submits a native form: every form is managed by React Hook Form,
    // and the name the user needs is on the visible combobox, which has one.
    hiddenSelectedMessage: { 'aria-hidden': 'true', style: { display: 'none' } },
    // The chevron is a second control announced beside the combobox, with no name of its own
    // (`aria-command-name`). It opens the same panel the combobox opens, so it is decoration.
    trigger: { 'aria-hidden': 'true' },
    // A disabled control is exempt from the contrast requirement, because nothing in it can be
    // acted on. PrimeReact marks the disabled state with a data attribute and dimming, which a
    // tool cannot read as "disabled" — so the dimmed placeholder is reported as a 2.32:1 failure.
    // Saying it in ARIA is the fix for both readers at once: axe applies the exemption, and a
    // screen reader announces the control as unavailable instead of offering it.
    input: ({ props }: { props: { disabled?: boolean } }) =>
      props.disabled ? { 'aria-disabled': 'true' } : {},
  },
  multiselect: {
    trigger: { 'aria-hidden': 'true' },
  },
  datatable: {
    // A table's scroll container can be panned with a mouse and not reached with a keyboard
    // unless it can be focused (`scrollable-region-focusable`). This is set for every table
    // rather than only those with `scrollable`, because whether a table overflows is not a
    // property of the table: the audit log's overflows from its column count, and any table
    // overflows on a narrow screen. The cost is one tab stop per table, which is what a
    // keyboard user needs in exactly the cases where it is not decoration.
    wrapper: { tabIndex: 0 },
  },
  chips: {
    // PrimeReact renders the chips as a listbox of options. Nothing in it is selectable — they
    // are entries the user typed and can remove — and modelling it that way produces three
    // violations at once: a text input inside a listbox is an invalid child
    // (`aria-required-children`), the <li> holding that input stops being a list item because
    // its parent is no longer a list (`listitem`), and the input is read as an unnamed ARIA
    // input field (`aria-input-field-name`).
    //
    // `role="list"` is not the answer either, which the audit said the moment it was tried: ARIA
    // allows a list only `listitem` children, and the text input is a child of this same
    // element, so it is invalid inside it however the <li> around it is labelled. Moving the
    // input out would mean reimplementing the component, so the container gives up its role
    // instead: the chips are read as the text they are, their remove buttons keep their names,
    // and the input is a plain labelled text field. The cost is that the number of entries is no
    // longer announced as "list, 3 items"; the gain is markup that is valid and therefore read
    // the same way by every screen reader rather than repaired differently by each.
    container: { role: 'presentation', 'aria-orientation': undefined },
    token: { role: 'presentation', 'aria-selected': undefined },
    inputToken: { role: 'presentation' },
  },
} as const;
