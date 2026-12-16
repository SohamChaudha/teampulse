import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as authApi from '../api/authApi.js';
import { ApiError, ERROR_KINDS } from '../api/client.js';
import * as statsApi from '../api/statsApi.js';
import * as teamsApi from '../api/teamsApi.js';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import StatisticsPage from '../pages/StatisticsPage.jsx';
import { mockLeaderboard, mockTeam, mockTeamAnalytics, mockUsers } from './fixtures/mockData.js';

describe('StatisticsPage', () => {
  it('renders batting and bowling leaderboards, team summary, and SVG charts from API response', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.player);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(statsApi, 'getTeamLeaderboard').mockResolvedValue(mockLeaderboard);
    vi.spyOn(statsApi, 'getTeamAnalytics').mockResolvedValue(mockTeamAnalytics);

    render(
      <MemoryRouter>
        <AuthProvider>
          <TeamProvider>
            <StatisticsPage />
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByRole('img', { name: /bar comparison chart for runs/i })).toBeInTheDocument();
    expect(screen.getByText('Batting Leaderboard')).toBeInTheDocument();
    expect(screen.getByText('Bowling Leaderboard')).toBeInTheDocument();
    expect(screen.getAllByText('Aarav Sharma').length).toBeGreaterThan(0);
  });

  it('shows honest BackendPendingNotice without sample data when stats API is unavailable', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.manager);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(statsApi, 'getTeamLeaderboard').mockRejectedValue(
      new ApiError({
        kind: ERROR_KINDS.ENDPOINT_UNAVAILABLE,
        status: 404,
        message: 'Not active yet',
        endpoint: '/api/v1/teams/team-1/stats/leaderboard',
      }),
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <TeamProvider>
            <StatisticsPage />
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/backend api pending \(phase 4\)/i)).toBeInTheDocument();
    expect(screen.queryByText('Aarav Sharma')).not.toBeInTheDocument();
  });
});
