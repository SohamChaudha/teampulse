import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as authApi from '../api/authApi.js';
import * as playersApi from '../api/playersApi.js';
import * as teamsApi from '../api/teamsApi.js';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import PlayersPage from '../pages/PlayersPage.jsx';
import { mockPlayers, mockTeam, mockUsers } from './fixtures/mockData.js';

function renderPlayers(userProfile) {
  vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(userProfile);
  vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
  vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);

  return render(
    <MemoryRouter>
      <AuthProvider>
        <TeamProvider>
          <PlayersPage />
        </TeamProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('PlayersPage', () => {
  it('supports search, filtering, and DELETE Remove / Archive confirmation for managers', async () => {
    const deleteSpy = vi.spyOn(playersApi, 'removeOrArchivePlayer').mockResolvedValue({});
    const user = userEvent.setup();
    renderPlayers(mockUsers.manager);

    expect(await screen.findByText('Aarav Sharma')).toBeInTheDocument();
    expect(screen.getByText('Rohan Verma')).toBeInTheDocument();

    await user.type(screen.getByLabelText(/search players by name/i), 'Rohan');
    expect(screen.queryByText('Aarav Sharma')).not.toBeInTheDocument();
    expect(screen.getByText('Rohan Verma')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /remove \/ archive/i }));
    expect(await screen.findByRole('dialog', { name: /remove \/ archive player/i })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /confirm remove \/ archive/i }));

    await waitFor(() => expect(deleteSpy).toHaveBeenCalledWith('p-2'));
  });

  it('gives coach Update Status only (no Add/Remove) and gives player read-only view', async () => {
    renderPlayers(mockUsers.coach);
    expect(await screen.findByText('Aarav Sharma')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /add player/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /remove \/ archive/i })).not.toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /update status/i }).length).toBeGreaterThan(0);
  });

  it('hides all player mutation buttons for player role', async () => {
    renderPlayers(mockUsers.player);
    expect(await screen.findByText('Aarav Sharma')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /add player/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /edit/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /update status/i })).not.toBeInTheDocument();
  });
});
