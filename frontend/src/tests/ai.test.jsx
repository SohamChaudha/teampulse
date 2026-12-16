import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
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

function renderAiCoach() {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <TeamProvider>
          <AiCoachPage />
        </TeamProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('AiCoachPage', () => {
  it('shows honest BackendPendingNotice when Phase 6 endpoints are unavailable', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(aiApi, 'listConversations').mockResolvedValue([]);
    vi.spyOn(aiApi, 'getPlayerRecommendations').mockRejectedValue(
      new ApiError({
        kind: ERROR_KINDS.ENDPOINT_UNAVAILABLE,
        status: 404,
        message: 'Not implemented yet',
        endpoint: '/api/v1/ai/players/p-1/recommendations',
      }),
    );

    renderAiCoach();

    expect(await screen.findByText(/backend api pending \(phases 5–6\)/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /analyze player/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /get team insights/i })).toBeInTheDocument();
    // Coach sees training suggested prompts, not match scheduling prompt
    expect(screen.getByRole('button', { name: /check venue availability for training/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /t20 match proposal/i })).not.toBeInTheDocument();
  });

  it('restricts player role to own recommendations and hides privileged triggers', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.player);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(aiApi, 'listConversations').mockResolvedValue([]);
    vi.spyOn(aiApi, 'getPlayerRecommendations').mockResolvedValue(mockRecommendations);

    renderAiCoach();

    expect(await screen.findByText(/2-Week Batting Block/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /analyze player/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /get team insights/i })).not.toBeInTheDocument();
    expect(screen.getByLabelText(/select player for ai recommendations/i)).toBeDisabled();
    expect(screen.getByRole('button', { name: /show my batting, bowling, and attendance/i })).toBeInTheDocument();
  });

  it('supports sending chat prompts, rendering structured stats & proposal preview, and confirming once', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.manager);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(aiApi, 'getPlayerRecommendations').mockResolvedValue([]);
    vi.spyOn(aiApi, 'listConversations').mockResolvedValue([]);

    const createConvSpy = vi.spyOn(aiApi, 'createConversation').mockResolvedValue({
      conversation_id: 'conv-1',
      team_id: 'team-1',
      title: 'Schedule Match',
      timezone: 'UTC',
      created_at: '2026-12-16T10:00:00Z',
      updated_at: '2026-12-16T10:00:00Z',
      expires_at: '2026-12-30T10:00:00Z',
    });

    const pendingAction = {
      action_id: 'act-1',
      conversation_id: 'conv-1',
      team_id: 'team-1',
      action_type: 'schedule_match',
      summary: 'Schedule T20 match for Pulse Strikers XI vs Harbor XI',
      payload: {
        opponent_name: 'Harbor XI',
        format: 'T20',
        venue: 'Sunset Oval',
        start_time: '2026-12-30T10:00:00+00:00',
        end_time: '2026-12-30T14:00:00+00:00',
      },
      status: 'pending',
      created_at: '2026-12-16T10:00:00Z',
      expires_at: '2026-12-16T10:15:00Z',
      resolved_at: null,
      result: null,
      error_message: null,
    };

    const sendSpy = vi.spyOn(aiApi, 'sendConversationMessage').mockResolvedValue({
      conversation: {
        conversation_id: 'conv-1',
        team_id: 'team-1',
        title: 'Schedule Match',
        timezone: 'UTC',
        created_at: '2026-12-16T10:00:00Z',
        updated_at: '2026-12-16T10:01:00Z',
        expires_at: '2026-12-30T10:00:00Z',
      },
      user_message: {
        message_id: 'm-u1',
        conversation_id: 'conv-1',
        role: 'user',
        content: 'Propose T20 match vs Harbor XI',
        structured_data: null,
        action_id: null,
        created_at: '2026-12-16T10:01:00Z',
      },
      assistant_message: {
        message_id: 'm-a1',
        conversation_id: 'conv-1',
        role: 'assistant',
        content: 'I prepared a match proposal vs Harbor XI for your review.',
        structured_data: {
          tool_results: [
            {
              tool: 'get_team_overview',
              response: {
                status: 'ok',
                data: {
                  team_name: 'Pulse Strikers XI',
                  matches_played: 5,
                  matches_won: 4,
                  win_percentage: 80.0,
                  active_players: 14,
                  top_run_scorers: [{ full_name: 'Aarav Sharma', runs: 420 }],
                },
              },
            },
          ],
        },
        action_id: 'act-1',
        created_at: '2026-12-16T10:01:05Z',
      },
      pending_action: pendingAction,
      tool_results: [],
    });

    const confirmSpy = vi.spyOn(aiApi, 'confirmAiAction').mockResolvedValue({
      action: {
        ...pendingAction,
        status: 'confirmed',
        resolved_at: '2026-12-16T10:02:00Z',
        result: { match_id: 'm-99' },
      },
      system_message: {
        message_id: 'm-sys1',
        conversation_id: 'conv-1',
        role: 'system',
        content: 'Confirmed and executed: Schedule T20 match for Pulse Strikers XI vs Harbor XI',
        structured_data: { action_result: { match_id: 'm-99' } },
        action_id: 'act-1',
        created_at: '2026-12-16T10:02:00Z',
      },
    });

    const user = userEvent.setup();
    renderAiCoach();

    const textarea = await screen.findByLabelText(/ask teampulse ai assistant/i);
    await user.type(textarea, 'Propose T20 match vs Harbor XI');
    await user.click(screen.getByRole('button', { name: /send message/i }));

    await waitFor(() => expect(createConvSpy).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(sendSpy).toHaveBeenCalledWith('conv-1', 'Propose T20 match vs Harbor XI'),
    );

    expect(await screen.findByText(/Aarav Sharma \(420 runs\)/i)).toBeInTheDocument();
    expect(screen.getByTestId('proposal-card-act-1')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /confirm & save/i }));
    await waitFor(() => expect(confirmSpy).toHaveBeenCalledWith('act-1'));
    expect(await screen.findByText(/Match ID: m-99/i)).toBeInTheDocument();
  });

  it('handles reject action and displays honest error banner on AI API failures', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.manager);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(aiApi, 'getPlayerRecommendations').mockResolvedValue([]);
    vi.spyOn(aiApi, 'listConversations').mockResolvedValue([
      {
        conversation_id: 'conv-2',
        team_id: 'team-1',
        title: 'Existing Chat',
        timezone: 'UTC',
        created_at: '2026-12-16T10:00:00Z',
        updated_at: '2026-12-16T10:00:00Z',
        expires_at: '2026-12-30T10:00:00Z',
      },
    ]);
    const actPending = {
      action_id: 'act-2',
      conversation_id: 'conv-2',
      team_id: 'team-1',
      action_type: 'schedule_training',
      summary: 'Schedule batting nets',
      payload: {
        title: 'Batting Nets',
        training_type: 'batting',
        venue: 'Oval Nets',
        start_time: '2026-12-29T09:00:00Z',
        end_time: '2026-12-29T11:00:00Z',
      },
      status: 'pending',
      created_at: '2026-12-16T10:00:00Z',
      expires_at: '2026-12-16T10:15:00Z',
    };
    vi.spyOn(aiApi, 'getConversation').mockResolvedValue({
      conversation_id: 'conv-2',
      team_id: 'team-1',
      title: 'Existing Chat',
      timezone: 'UTC',
      created_at: '2026-12-16T10:00:00Z',
      updated_at: '2026-12-16T10:00:00Z',
      expires_at: '2026-12-30T10:00:00Z',
      messages: [
        {
          message_id: 'm-2',
          conversation_id: 'conv-2',
          role: 'assistant',
          content: 'Prepared training session proposal.',
          structured_data: null,
          action_id: 'act-2',
          created_at: '2026-12-16T10:00:05Z',
        },
      ],
      actions: [actPending],
    });
    const rejectSpy = vi.spyOn(aiApi, 'rejectAiAction').mockResolvedValue({
      action: { ...actPending, status: 'rejected' },
      system_message: {
        message_id: 'm-sys2',
        conversation_id: 'conv-2',
        role: 'system',
        content: 'Action rejected by user.',
        action_id: 'act-2',
        created_at: '2026-12-16T10:02:00Z',
      },
    });
    vi.spyOn(aiApi, 'sendConversationMessage').mockRejectedValue(
      new ApiError({
        kind: ERROR_KINDS.NETWORK_OR_SERVER,
        status: 503,
        message: 'Gemini API credentials are not configured.',
        endpoint: '/api/v1/ai/conversations/conv-2/messages',
      }),
    );

    const user = userEvent.setup();
    renderAiCoach();

    await user.click(await screen.findByRole('button', { name: /reject/i }));
    await waitFor(() => expect(rejectSpy).toHaveBeenCalledWith('act-2'));

    await user.type(screen.getByLabelText(/ask teampulse ai assistant/i), 'Check stats');
    await user.click(screen.getByRole('button', { name: /send message/i }));
    expect(await screen.findByText(/Gemini API credentials are not configured\./i)).toBeInTheDocument();
  });

  it('prevents duplicate chat submissions while a request is in flight and supports deleting conversations', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.manager);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(aiApi, 'getPlayerRecommendations').mockResolvedValue([]);
    vi.spyOn(aiApi, 'listConversations').mockResolvedValue([
      {
        conversation_id: 'conv-busy',
        team_id: 'team-1',
        title: 'Busy Chat',
        timezone: 'UTC',
        created_at: '2026-12-16T10:00:00Z',
        updated_at: '2026-12-16T10:00:00Z',
        expires_at: '2026-12-30T10:00:00Z',
      },
    ]);
    vi.spyOn(aiApi, 'getConversation').mockResolvedValue({
      conversation_id: 'conv-busy',
      team_id: 'team-1',
      title: 'Busy Chat',
      timezone: 'UTC',
      created_at: '2026-12-16T10:00:00Z',
      updated_at: '2026-12-16T10:00:00Z',
      expires_at: '2026-12-30T10:00:00Z',
      messages: [],
      actions: [],
    });

    let resolveSend;
    const sendSpy = vi.spyOn(aiApi, 'sendConversationMessage').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveSend = resolve;
        }),
    );
    const deleteSpy = vi.spyOn(aiApi, 'deleteConversation').mockResolvedValue({ status: 'ok' });

    const user = userEvent.setup();
    renderAiCoach();

    const textarea = await screen.findByLabelText(/ask teampulse ai assistant/i);
    await user.type(textarea, 'Upcoming matches');
    const sendBtn = screen.getByRole('button', { name: /send message/i });
    await user.click(sendBtn);

    expect(sendBtn).toBeDisabled();
    await user.click(sendBtn);
    expect(sendSpy).toHaveBeenCalledTimes(1);

    resolveSend({
      conversation: {
        conversation_id: 'conv-busy',
        team_id: 'team-1',
        title: 'Busy Chat',
        timezone: 'UTC',
        created_at: '2026-12-16T10:00:00Z',
        updated_at: '2026-12-16T10:01:00Z',
        expires_at: '2026-12-30T10:00:00Z',
      },
      user_message: {
        message_id: 'mu-1',
        conversation_id: 'conv-busy',
        role: 'user',
        content: 'Upcoming matches',
        structured_data: null,
        action_id: null,
        created_at: '2026-12-16T10:01:00Z',
      },
      assistant_message: {
        message_id: 'ma-1',
        conversation_id: 'conv-busy',
        role: 'assistant',
        content: 'No upcoming matches found.',
        structured_data: null,
        action_id: null,
        created_at: '2026-12-16T10:01:05Z',
      },
      pending_action: null,
      tool_results: [],
    });

    expect(await screen.findByText(/No upcoming matches found\./i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^delete$/i }));
    await waitFor(() => expect(deleteSpy).toHaveBeenCalledWith('conv-busy'));
  });
});
