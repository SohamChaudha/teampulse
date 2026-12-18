import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as authApi from '../api/authApi.js';
import * as playersApi from '../api/playersApi.js';
import * as teamsApi from '../api/teamsApi.js';
import * as trainingApi from '../api/trainingApi.js';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import TrainingPage from '../pages/TrainingPage.jsx';
import { mockAttendance, mockPlayers, mockSessions, mockTeam, mockUsers } from './fixtures/mockData.js';

describe('TrainingPage', () => {
  it('renders sessions, allows editing session, and marks attendance', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(trainingApi, 'listTrainingSessions').mockResolvedValue(mockSessions);
    vi.spyOn(trainingApi, 'listTrainingPlans').mockResolvedValue([]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(trainingApi, 'getSessionAttendance').mockResolvedValue(mockAttendance);
    const markSpy = vi.spyOn(trainingApi, 'markSessionAttendance').mockResolvedValue([]);
    const updateSpy = vi.spyOn(trainingApi, 'updateTrainingSession').mockResolvedValue(mockSessions[0]);

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AuthProvider>
          <TeamProvider>
            <TrainingPage />
          </TeamProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText('Powerplay Batting Nets')).toBeInTheDocument();
    const editBtn = screen.getByRole('button', { name: /edit session/i });
    expect(editBtn).toBeEnabled();

    await user.click(editBtn);
    await user.click(screen.getByRole('button', { name: /save session/i }));
    await waitFor(() => expect(updateSpy).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    const attendanceSelect = await screen.findByLabelText(/attendance for rohan verma/i);
    await user.selectOptions(attendanceSelect, 'absent');
    await user.click(screen.getByRole('button', { name: /save attendance/i }));

    await waitFor(() =>
      expect(markSpy).toHaveBeenCalledWith(
        's-1',
        expect.objectContaining({
          records: expect.arrayContaining([
            expect.objectContaining({ player_id: 'p-2', status: 'absent' }),
          ]),
        }),
      ),
    );
  });
});
