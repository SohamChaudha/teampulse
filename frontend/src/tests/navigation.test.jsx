import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as authApi from '../api/authApi.js';
import * as matchesApi from '../api/matchesApi.js';
import * as playersApi from '../api/playersApi.js';
import * as statsApi from '../api/statsApi.js';
import * as systemApi from '../api/systemApi.js';
import * as teamsApi from '../api/teamsApi.js';
import * as trainingApi from '../api/trainingApi.js';
import App from '../App.jsx';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import { mockTeam, mockUsers } from './fixtures/mockData.js';

function renderAppAt(route) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <AuthProvider>
        <TeamProvider>
          <App />
        </TeamProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('Navigation and Role Guards', () => {
  it('redirects unauthenticated users to /login', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockRejectedValue({ status: 401 });
    vi.spyOn(systemApi, 'getHealth').mockResolvedValue({ status: 'ok' });

    renderAppAt('/dashboard');
    expect(await screen.findByRole('heading', { name: /sign in to teampulse/i })).toBeInTheDocument();
  });

  it('restricts /teams to admin and manager, hiding Team Setup link from coach and player', async () => {
    vi.spyOn(systemApi, 'getHealth').mockResolvedValue({ status: 'ok' });
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue([]);
    vi.spyOn(matchesApi, 'listTeamMatches').mockResolvedValue([]);
    vi.spyOn(trainingApi, 'listTrainingSessions').mockResolvedValue([]);
    vi.spyOn(statsApi, 'getTeamLeaderboard').mockResolvedValue({ batting: [], bowling: [] });
    vi.spyOn(statsApi, 'getTeamAnalytics').mockResolvedValue(null);

    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    renderAppAt('/teams');
    expect(await screen.findByText(/access restricted/i)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /team setup/i })).not.toBeInTheDocument();
  });

  it('allows admin and manager to open Team Setup', async () => {
    vi.spyOn(systemApi, 'getHealth').mockResolvedValue({ status: 'ok' });
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.admin);

    renderAppAt('/teams');
    expect(await screen.findByRole('heading', { name: /team setup/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /team setup/i })).toBeInTheDocument();
  });
});
