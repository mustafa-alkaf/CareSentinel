import { hasAnyRole, type Role } from '../auth/roles';

export type NavItem = {
  label: string;
  icon: string;
  path: string;
  /** Roles allowed to see the item. Omitted: everyone, including anonymous visitors. */
  roles?: readonly Role[];
  /** Visible only to signed-in users (with any role). */
  requiresAuth?: boolean;
};

export type NavSection = { label: string; items: NavItem[] };

export const NAVIGATION: NavSection[] = [
  {
    label: 'Care',
    items: [
      { label: 'Dashboard', icon: 'pi pi-home', path: '/dashboard' },
      { label: 'Symptom check', icon: 'pi pi-search', path: '/symptom-assessment' },
      {
        label: 'Guided interview',
        icon: 'pi pi-comments',
        path: '/symptom-interview',
        roles: ['patient', 'doctor', 'nurse'],
      },
    ],
  },
  {
    label: 'My care',
    items: [
      {
        label: 'My appointments',
        icon: 'pi pi-calendar',
        path: '/my/appointments',
        roles: ['patient'],
      },
      { label: 'My health', icon: 'pi pi-heart', path: '/my/health', roles: ['patient'] },
      { label: 'My profile', icon: 'pi pi-id-card', path: '/my/profile', roles: ['patient'] },
    ],
  },
  {
    label: 'Clinic',
    items: [
      {
        label: "Today's queue",
        icon: 'pi pi-users',
        path: '/clinic/queue',
        roles: ['doctor', 'nurse', 'receptionist', 'clinic_admin'],
      },
      {
        label: 'Patients',
        icon: 'pi pi-address-book',
        path: '/clinic/patients',
        roles: ['doctor', 'nurse', 'receptionist', 'clinic_admin'],
      },
      {
        label: 'Results to review',
        icon: 'pi pi-chart-bar',
        path: '/clinic/results',
        roles: ['doctor'],
      },
    ],
  },
  {
    label: 'Clinical knowledge',
    items: [
      { label: 'Symptoms', icon: 'pi pi-list', path: '/clinical-knowledge/symptoms' },
      { label: 'Conditions', icon: 'pi pi-book', path: '/clinical-knowledge/conditions' },
    ],
  },
  {
    label: 'Population health',
    items: [
      {
        label: 'Surveillance',
        icon: 'pi pi-chart-line',
        path: '/surveillance',
        roles: ['public_health_analyst', 'clinic_admin'],
      },
    ],
  },
  {
    label: 'Administration',
    items: [
      {
        label: 'Audit log',
        icon: 'pi pi-shield',
        path: '/admin/audit-log',
        roles: ['clinic_admin'],
      },
      {
        label: 'Emergency access',
        icon: 'pi pi-lock-open',
        path: '/admin/emergency-access',
        roles: ['clinic_admin'],
      },
      { label: 'System status', icon: 'pi pi-server', path: '/system/status' },
    ],
  },
  {
    label: 'Platform',
    items: [
      { label: 'My account', icon: 'pi pi-user', path: '/account', requiresAuth: true },
      { label: 'Roadmap', icon: 'pi pi-map', path: '/roadmap' },
    ],
  },
];

/** The navigation a user may see; empty sections are dropped. */
export function visibleNavigation(isAuthenticated: boolean, roles: readonly Role[]): NavSection[] {
  return NAVIGATION.map((section) => ({
    ...section,
    items: section.items.filter(
      (item) =>
        (!item.requiresAuth || isAuthenticated) &&
        (!item.roles || (isAuthenticated && hasAnyRole(roles, item.roles))),
    ),
  })).filter((section) => section.items.length > 0);
}
