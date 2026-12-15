import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as authApi from '../api/authApi.js';
import * as systemApi from '../api/systemApi.js';
import * as teamsApi from '../api/teamsApi.js';
import Topbar from '../components/layout/Topbar.jsx';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import LoginPage from '../pages/LoginPage.jsx';
import RegisterPage from '../pages/RegisterPage.jsx';
import { mockTeam, mockUsers } from './fixtures/mockData.js';

describe('Authentication UI', () => {
  it('validates login inputs, logs in without storing tokens in localStorage, and logs out', async () => {
    vi.spyOn(systemApi, 'getHealth').mockResolvedValue({ status: 'ok' });
    vi.spyOn(authApi, 'getCurrentUser').mockRejectedValue({ status: 401 });
    const loginSpy = vi.spyOn(authApi, 'loginUser').mockResolvedValue({ user: mockUsers.manager });
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    const logoutSpy = vi.spyOn(authApi, 'logoutUser').mockResolvedValue({});

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AuthProvider>
          <TeamProvider>
            <LoginPage />
            <Topbar onToggleMenu={() => {}} />
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    await user.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByText(/enter a valid email address/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/email/i), 'manager@teampulse.test');
    await user.type(screen.getByLabelText(/password/i), 'StrongPass123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() => expect(loginSpy).toHaveBeenCalled());
    expect(localStorage.length).toBe(0);
    expect((await screen.findAllByText('Team Manager')).length).toBeGreaterThan(0);

    await user.click(screen.getByRole('button', { name: /logout/i }));
    await waitFor(() => expect(logoutSpy).toHaveBeenCalled());
  });

  it('register page exposes no role selector and submits only safe registration fields', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockRejectedValue({ status: 401 });
    const registerSpy = vi.spyOn(authApi, 'registerUser').mockResolvedValue({ user_id: 'u-new' });

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AuthProvider>
          <RegisterPage />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/role/i)).not.toBeInTheDocument();

    await user.type(screen.getByLabelText(/full name/i), 'New Player');
    await user.type(screen.getByLabelText(/^email$/i), 'new@teampulse.test');
    await user.type(screen.getByLabelText(/^password$/i), 'Password123');
    await user.type(screen.getByLabelText(/confirm password/i), 'Password123');
    await user.click(screen.getByRole('button', { name: /register/i }));

    await waitFor(() =>
      expect(registerSpy).toHaveBeenCalledWith({
        full_name: 'New Player',
        email: 'new@teampulse.test',
        password: 'Password123',
      }),
    );
    expect(await screen.findByText(/account created successfully/i)).toBeInTheDocument();
  });
});
