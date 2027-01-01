import { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { Button } from 'primereact/button';
import { Sidebar } from 'primereact/sidebar';
import { Tag } from 'primereact/tag';
import { visibleNavigation } from '../../app/navigation';
import { documentTitle, screenName } from '../../app/title';
import { ROLE_LABELS } from '../../auth/roles';
import { useSession } from '../../auth/useSession';

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const session = useSession();
  return (
    <nav aria-label="Main navigation">
      {visibleNavigation(session.isAuthenticated, session.roles).map((section) => (
        <div className="nav-section" key={section.label}>
          <h3>{section.label}</h3>
          <ul>
            {section.items.map((item) => (
              <li key={item.path}>
                <NavLink
                  to={item.path}
                  onClick={onNavigate}
                  className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}
                >
                  <i className={item.icon} aria-hidden="true" />
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function UserMenu() {
  const session = useSession();
  if (session.isLoading) return <span className="user-menu">Checking session…</span>;
  if (!session.isAuthenticated) {
    return (
      <div className="user-menu">
        <Button
          label="Sign in"
          icon="pi pi-sign-in"
          size="small"
          onClick={() => session.signIn()}
        />
      </div>
    );
  }
  return (
    <div className="user-menu">
      <span className="user-name">{session.displayName}</span>
      {session.roles.map((role) => (
        <Tag key={role} value={ROLE_LABELS[role]} severity="info" />
      ))}
      <Button
        label="Sign out"
        icon="pi pi-sign-out"
        size="small"
        text
        onClick={() => session.signOut()}
      />
    </div>
  );
}

/**
 * Name the screen, for the tab and for a screen reader.
 *
 * Changing the view without changing the document is what makes a single-page application fast
 * and what makes it silent: nothing is announced, so a user who navigates by listening is given
 * no sign that anything happened. Setting the title is what a browser announces on a real
 * navigation, and the live region below says it again for the readers that do not.
 */
function useScreenAnnouncement(): string {
  const { pathname } = useLocation();
  useEffect(() => {
    document.title = documentTitle(pathname);
  }, [pathname]);
  return screenName(pathname) ?? '';
}

export function AppShell() {
  const [open, setOpen] = useState(false);
  const announced = useScreenAnnouncement();
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <aside className="sidebar">
        <div className="brand">
          <i className="pi pi-shield" aria-hidden="true" />
          CareSentinel
        </div>
        <Navigation />
      </aside>
      <Sidebar visible={open} onHide={() => setOpen(false)} header="CareSentinel">
        <Navigation onNavigate={() => setOpen(false)} />
      </Sidebar>
      <div className="workspace">
        <header>
          <Button
            className="mobile-menu"
            text
            icon="pi pi-bars"
            aria-label="Open navigation"
            onClick={() => setOpen(true)}
          />
          <span className="environment">Research preview · not a medical device</span>
          <UserMenu />
        </header>
        <main id="main-content">
          <Outlet />
        </main>
        <p aria-live="polite" className="sr-only">
          {announced}
        </p>
      </div>
    </div>
  );
}
