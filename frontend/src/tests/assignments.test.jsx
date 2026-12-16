import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as authApi from '../api/authApi.js';
import * as playersApi from '../api/playersApi.js';
import * as teamsApi from '../api/teamsApi.js';
import * as usersApi from '../api/usersApi.js';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import PlayersPage from '../pages/PlayersPage.jsx';
import TeamSetupPage from '../pages/TeamSetupPage.jsx';
import { mockPlayers, mockTeam, mockUsers } from './fixtures/mockData.js';

const EXTRA_MANAGER = {
  user_id: 'u-mgr-2',
  email: 'mgr2@teampulse.example.com',
  full_name: 'Second Manager',
  role: 'manager',
  team_ids: [],
  player_id: null,
  is_active: true,
};

const EXTRA_COACH = {
  user_id: 'u-coach-2',
  email: 'coach2@teampulse.example.com',
  full_name: 'Bowling Coach',
  role: 'coach',
  team_ids: [],
  player_id: null,
  is_active: true,
};

const UNLINKED_PLAYER_USER = {
  user_id: 'u-player-2',
  email: 'player2@teampulse.example.com',
  full_name: 'Rohan Account',
  role: 'player',
  team_ids: [],
  player_id: null,
  is_active: true,
};

function renderWithProviders(userProfile, ui) {
  vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(userProfile);
  vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);

  return render(
    <MemoryRouter>
      <AuthProvider>
        <TeamProvider>{ui}</TeamProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('Team & Player Assignment UI', () => {
  it('lets Admin reassign manager and toggle coaches on TeamSetupPage', async () => {
    vi.spyOn(usersApi, 'listUsers').mockImplementation(async ({ role }) => {
      if (role === 'manager') return [mockUsers.manager, EXTRA_MANAGER];
      if (role === 'admin') return [mockUsers.admin];
      if (role === 'coach') return [mockUsers.coach, EXTRA_COACH];
      return [];
    });
    const updateTeamSpy = vi.spyOn(teamsApi, 'updateTeam').mockResolvedValue({
      ...mockTeam,
      manager_user_id: 'u-mgr-2',
      coach_user_ids: ['u-coach-1', 'u-coach-2'],
    });

    const user = userEvent.setup();
    renderWithProviders(mockUsers.admin, <TeamSetupPage />);

    const editBtn = await screen.findByRole('button', { name: /edit active team/i });
    await user.click(editBtn);

    const mgrSelect = await screen.findByLabelText(/assigned team manager/i);
    await user.selectOptions(mgrSelect, 'u-mgr-2');

    const secondCoachCheckbox = await screen.findByRole('checkbox', { name: /bowling coach/i });
    await user.click(secondCoachCheckbox);

    await user.click(screen.getByRole('button', { name: /update team/i }));

    await waitFor(() =>
      expect(updateTeamSpy).toHaveBeenCalledWith(
        'team-1',
        expect.objectContaining({
          manager_user_id: 'u-mgr-2',
          coach_user_ids: ['u-coach-1', 'u-coach-2'],
        }),
      ),
    );
  });

  it('restricts Manager on TeamSetupPage to coach assignments without manager selector', async () => {
    vi.spyOn(usersApi, 'listUsers').mockImplementation(async ({ role }) => {
      if (role === 'coach') return [mockUsers.coach, EXTRA_COACH];
      return [];
    });

    const user = userEvent.setup();
    renderWithProviders(mockUsers.manager, <TeamSetupPage />);

    await user.click(await screen.findByRole('button', { name: /edit active team/i }));
    expect(screen.queryByRole('combobox', { name: /assigned team manager/i })).not.toBeInTheDocument();
    expect(await screen.findByRole('checkbox', { name: /bowling coach/i })).toBeInTheDocument();
  });

  it('lets Manager link an eligible Player account when creating a player', async () => {
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(usersApi, 'listUsers').mockResolvedValue([mockUsers.player, UNLINKED_PLAYER_USER]);
    const createPlayerSpy = vi.spyOn(playersApi, 'createPlayer').mockResolvedValue({
      player_id: 'p-new',
      team_id: 'team-1',
      full_name: 'Rohan New',
      playing_role: 'bowler',
      status: 'active',
      linked_user_id: 'u-player-2',
    });

    const user = userEvent.setup();
    renderWithProviders(mockUsers.manager, <PlayersPage />);

    await user.click(await screen.findByRole('button', { name: /add player/i }));
    const dialog = await screen.findByRole('dialog', { name: /add cricket player/i });
    await user.type(within(dialog).getByLabelText(/full name/i), 'Rohan New');

    const linkSelect = await within(dialog).findByLabelText(/linked player user account/i);
    await waitFor(() =>
      expect(within(dialog).getByRole('option', { name: /player2@teampulse\.example\.com/i })).toBeInTheDocument(),
    );
    // mockUsers.player already has player_id: 'p-1', so only unlinked user should appear
    expect(within(dialog).queryByRole('option', { name: /player@teampulse\.example\.com/i })).not.toBeInTheDocument();
    await user.selectOptions(linkSelect, 'u-player-2');

    await user.click(within(dialog).getByRole('button', { name: /^add player$/i }));

    await waitFor(() =>
      expect(createPlayerSpy).toHaveBeenCalledWith(
        'team-1',
        expect.objectContaining({
          full_name: 'Rohan New',
          linked_user_id: 'u-player-2',
        }),
      ),
    );
  });
});
