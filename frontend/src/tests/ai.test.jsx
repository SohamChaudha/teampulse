import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as aiApi from '../api/aiApi.js';
import * as authApi from '../api/authApi.js';
import { ApiError, ERROR_KINDS } from '../api/client.js';
import * as playersApi from '../api/playersApi.js';
import * as teamsApi from '../api/teamsApi.js';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import AiCoachPage from '../pages/AiCoachPage.jsx';
import { mockPlayers, mockRecommendations, mockTeam, mockUsers } from './fixtures/mockData.js';

describe('AiCoachPage', () => {
  it('shows honest BackendPendingNotice when AI backend endpoints are unavailable', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(aiApi, 'getPlayerRecommendations').mockRejectedValue(
      new ApiError({
        kind: ERROR_KINDS.ENDPOINT_UNAVAILABLE,
        status: 404,
        message: 'Not implemented yet',
        endpoint: '/api/v1/ai/players/p-1/recommendations',
      }),
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <TeamProvider>
            <AiCoachPage />
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/backend api pending \(phases 5–6\)/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /analyze player/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /get team insights/i })).toBeInTheDocument();
  });

  it('restricts player role to own recommendations and hides analysis/team-insights triggers', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.player);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(aiApi, 'getPlayerRecommendations').mockResolvedValue(mockRecommendations);

    render(
      <MemoryRouter>
        <AuthProvider>
          <TeamProvider>
            <AiCoachPage />
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/2-Week Batting Block/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /analyze player/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /get team insights/i })).not.toBeInTheDocument();
    expect(screen.getByLabelText(/select player for ai recommendations/i)).toBeDisabled();
  });
});
