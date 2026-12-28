import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { OIDC_AUTHORITY, OIDC_CLIENT_ID, getAccessToken } from '../src/auth/config';
import { RequireAuth } from '../src/auth/RequireAuth';
import { api } from '../src/services/api';

const session = vi.hoisted(() => ({
  isLoading: false,
  isAuthenticated: false,
  roles: [] as string[],
  signIn: vi.fn(),
}));
vi.mock('../src/auth/useSession', () => ({ useSession: () => session }));

const auth = vi.hoisted(() => ({
  isLoading: false,
  isAuthenticated: true,
  error: undefined as Error | undefined,
  user: { state: { returnTo: '/account' } as unknown },
}));
vi.mock('react-oidc-context', () => ({ useAuth: () => auth }));

const storageKey = `oidc.user:${OIDC_AUTHORITY}:${OIDC_CLIENT_ID}`;

describe('RequireAuth', () => {
  it('asks anonymous users to sign in', () => {
    Object.assign(session, { isAuthenticated: false, roles: [] });
    render(<RequireAuth>secret</RequireAuth>);
    expect(screen.getByText('Sign in required')).toBeInTheDocument();
    expect(screen.queryByText('secret')).not.toBeInTheDocument();
  });

  it('denies users without a required role', () => {
    Object.assign(session, { isAuthenticated: true, roles: ['doctor'] });
    render(<RequireAuth roles={['clinic_admin']}>secret</RequireAuth>);
    expect(screen.getByText('Access denied')).toBeInTheDocument();
    expect(screen.getByText(/Clinic admin/)).toBeInTheDocument();
  });

  it('renders content for authorized users', () => {
    Object.assign(session, { isAuthenticated: true, roles: ['clinic_admin'] });
    render(<RequireAuth roles={['clinic_admin']}>secret</RequireAuth>);
    expect(screen.getByText('secret')).toBeInTheDocument();
  });
});

describe('AuthCallbackPage', () => {
  async function landOn(returnTo: string) {
    auth.user = { state: { returnTo } };
    const { default: AuthCallbackPage } = await import('../src/auth/AuthCallbackPage');
    render(
      <MemoryRouter initialEntries={['/auth/callback']}>
        <Routes>
          <Route path="/auth/callback" element={<AuthCallbackPage />} />
          <Route path="/account" element={<p>account page</p>} />
          <Route path="/dashboard" element={<p>dashboard page</p>} />
        </Routes>
      </MemoryRouter>,
    );
  }

  it('returns the user to where they started', async () => {
    await landOn('/account');
    expect(screen.getByText('account page')).toBeInTheDocument();
  });

  it('refuses to redirect off-site', async () => {
    await landOn('//evil.example/phish');
    expect(screen.getByText('dashboard page')).toBeInTheDocument();
  });
});

describe('access token', () => {
  beforeEach(() => sessionStorage.clear());
  afterEach(() => sessionStorage.clear());

  const store = (expiresInSeconds: number) =>
    sessionStorage.setItem(
      storageKey,
      JSON.stringify({
        access_token: 'token-123',
        expires_at: Math.floor(Date.now() / 1000) + expiresInSeconds,
      }),
    );

  it('is read from session storage', () => {
    store(300);
    expect(getAccessToken()).toBe('token-123');
  });

  it('is ignored once expired', () => {
    store(-10);
    expect(getAccessToken()).toBeUndefined();
  });

  it('is attached to API requests as a bearer token', async () => {
    store(300);
    const seen: string[] = [];
    await api.get('/me', {
      adapter: async (config) => {
        seen.push(String(config.headers.get('Authorization')));
        return { data: {}, status: 200, statusText: 'OK', headers: {}, config };
      },
    });
    expect(seen).toEqual(['Bearer token-123']);
  });
});
