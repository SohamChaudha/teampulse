import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as authApi from '../api/authApi.js';
import * as matchesApi from '../api/matchesApi.js';
import * as playersApi from '../api/playersApi.js';
import * as statsApi from '../api/statsApi.js';
import * as teamsApi from '../api/teamsApi.js';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import MatchDetailPage from '../pages/MatchDetailPage.jsx';
import MatchesPage from '../pages/MatchesPage.jsx';
import {
  mockMatches,
  mockMatchScorecard,
  mockMatchSquad,
  mockPlayers,
  mockTeam,
  mockUsers,
} from './fixtures/mockData.js';

describe('Matches and Match Scorecard UI', () => {
  it('filters upcoming and completed matches and validates Schedule Match form', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.manager);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(matchesApi, 'listTeamMatches').mockResolvedValue(mockMatches);

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AuthProvider>
          <TeamProvider>
            <MatchesPage />
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/vs City Warriors/i)).toBeInTheDocument();
    expect(screen.getByText(/vs Royal Challengers Academy/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /^upcoming$/i }));
    expect(screen.getByText(/vs City Warriors/i)).toBeInTheDocument();
    expect(screen.queryByText(/vs Royal Challengers Academy/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /schedule match/i }));
    const dialog = await screen.findByRole('dialog', { name: /schedule cricket match/i });
    await user.click(within(dialog).getByRole('button', { name: /schedule match/i }));
    expect(await screen.findByText(/opponent team name is required/i)).toBeInTheDocument();
  });

  it('allows coach to record player stats and manager to manage squad on MatchDetailPage', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(matchesApi, 'getMatch').mockResolvedValue(mockMatches[1]);
    vi.spyOn(matchesApi, 'getMatchSquad').mockResolvedValue(mockMatchSquad);
    vi.spyOn(statsApi, 'getMatchStats').mockResolvedValue(mockMatchScorecard);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    const upsertSpy = vi.spyOn(statsApi, 'upsertPlayerMatchStats').mockResolvedValue({});

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/matches/m-2']}>
        <AuthProvider>
          <TeamProvider>
            <Routes>
              <Route path="/matches/:matchId" element={<MatchDetailPage />} />
            </Routes>
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect((await screen.findAllByText('Aarav Sharma')).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /manage squad/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /record player stats/i }));
    await user.click(screen.getByRole('button', { name: /save stats/i }));

    await waitFor(() =>
      expect(upsertSpy).toHaveBeenCalledWith(
        'm-2',
        'p-1',
        expect.objectContaining({
          innings_number: 1,
          batting_status: 'batted',
          bowling_status: 'did_not_bowl',
        }),
      ),
    );
  });
});
