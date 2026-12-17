import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as aiApi from '../api/aiApi.js';
import * as authApi from '../api/authApi.js';
import * as playersApi from '../api/playersApi.js';
import * as statsApi from '../api/statsApi.js';
import * as teamsApi from '../api/teamsApi.js';
import * as trainingApi from '../api/trainingApi.js';
import { AuthProvider } from '../context/AuthContext.jsx';
import { TeamProvider } from '../context/TeamContext.jsx';
import AiCoachPage from '../pages/AiCoachPage.jsx';
import PlayerDetailPage from '../pages/PlayerDetailPage.jsx';
import StatisticsPage from '../pages/StatisticsPage.jsx';
import TrainingPage from '../pages/TrainingPage.jsx';
import {
  mockAttendance,
  mockLeaderboard,
  mockPlayers,
  mockSessions,
  mockTeam,
  mockTeamAnalytics,
  mockUsers,
} from './fixtures/mockData.js';

function renderWithProviders(ui, initialEntry = '/') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <AuthProvider>
        <TeamProvider>{ui}</TeamProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe('Phase 6 Coaching, Comparison, Plans & Progress UI', () => {
  it('supports Phase 6 player analysis, saving draft plan, approving, and team insights on AiCoachPage', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(aiApi, 'listConversations').mockResolvedValue([]);

    const savedPlan = {
      plan_id: 'plan-1',
      team_id: 'team-1',
      target_type: 'player',
      player_id: 'p-1',
      target_player_ids: ['p-1'],
      title: 'Aarav Weekly Strike Plan',
      plan_scope: 'weekly',
      duration_days: 7,
      match_format: 'T20',
      objectives: 'Middle-overs strike rotation',
      evidence_snapshot: {
        strengths: [{ title: 'Consistent Scoring', measured_facts: 'Avg 52.5 in T20' }],
        weaknesses: [],
      },
      activities: [
        {
          training_objective: 'Rotate strike',
          training_type: 'batting',
          drill_name: 'Gap Placement Nets',
          drill_description: 'Target singles into deep pockets.',
          duration_minutes: 60,
          intensity: 'moderate',
          reason_for_recommendation: 'Middle-overs tempo',
          supporting_evidence: '5 T20 innings',
          measurable_improvement_target: 'Reduce dot balls',
          recovery_notes: 'Cool down stretches',
        },
      ],
      baseline_metrics: { evaluated_format: 'T20', batting_average: 52.5 },
      status: 'draft',
      source: 'ai_generated',
      version: 1,
      created_by: 'u-coach-1',
      approved_by: null,
      approved_at: null,
      created_at: '2026-12-16T10:00:00Z',
      updated_at: '2026-12-16T10:00:00Z',
      linked_session_ids: [],
      linked_sessions: [],
    };

    const getRecsSpy = vi
      .spyOn(aiApi, 'getPlayerRecommendations')
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([])
      .mockResolvedValue([savedPlan]);

    const analyzeSpy = vi.spyOn(aiApi, 'analyzePlayerPerformance').mockResolvedValue({
      assessment: {
        player_id: 'p-1',
        team_id: 'team-1',
        full_name: 'Aarav Sharma',
        playing_role: 'batsman',
        status: 'active',
        evaluated_format: 'T20',
        overall_sufficiency: 'sufficient',
        insufficient_data: false,
        strengths: [
          {
            finding_id: 'f-1',
            polarity: 'strength',
            category: 'batting',
            title: 'Strong Average',
            supporting_metrics: { batting_average: 52.5 },
            analysis_period: 'T20 career',
            sample_size: 10,
            evidence_sufficiency: 'sufficient',
            measured_facts: '420 runs at 52.5 average',
            statistical_observation: 'Above threshold',
            possible_explanation: 'Consistent shot selection',
            suggested_improvement_area: 'Maintain powerplay intent',
          },
        ],
        weaknesses: [],
        observations: [],
        coaching_narrative: 'Aarav is scoring reliably across 10 T20 matches.',
        narrative_source: 'deterministic',
        disclaimers: [],
        analysis: {},
      },
      draft_recommendation: {
        player_id: 'p-1',
        team_id: 'team-1',
        full_name: 'Aarav Sharma',
        playing_role: 'batsman',
        player_status: 'active',
        title: 'Aarav Weekly Strike Plan',
        plan_scope: 'weekly',
        duration_days: 7,
        match_format: 'T20',
        objectives: 'Middle-overs strike rotation',
        injury_caution: false,
        clearance_required: false,
        exploratory_only: false,
        evidence_sufficiency: 'sufficient',
        existing_upcoming_sessions_count: 1,
        evidence_snapshot: savedPlan.evidence_snapshot,
        baseline_metrics: savedPlan.baseline_metrics,
        activities: savedPlan.activities,
        generation_source: 'deterministic',
        disclaimers: [],
        status: 'draft',
      },
    });
    const savePlanSpy = vi.spyOn(trainingApi, 'createTrainingPlan').mockResolvedValue(savedPlan);
    const approveSpy = vi
      .spyOn(trainingApi, 'approveTrainingPlan')
      .mockResolvedValue({ ...savedPlan, status: 'approved' });
    const teamInsightSpy = vi.spyOn(aiApi, 'queryTeamInsights').mockResolvedValue({
      team_id: 'team-1',
      team_name: 'Pulse Strikers XI',
      question: 'Summarize T20 form',
      summary: 'Team won 4 of 5 T20 matches with 80% win percentage.',
      generation_source: 'deterministic',
      analysis: {
        evaluated_format: 'T20',
        matches_analyzed: 5,
        outcomes: { won: 4, lost: 1 },
        team_strengths: ['Strong top-order run scoring.'],
        improvement_areas: ['Bowling economy rose in recent matches.'],
        coaching_recommendations: ['Focus on death-overs bowling lines.'],
      },
    });

    const user = userEvent.setup();
    renderWithProviders(<AiCoachPage />);

    await user.click(await screen.findByRole('button', { name: /analyze player/i }));
    await waitFor(() => expect(analyzeSpy).toHaveBeenCalled());
    expect(await screen.findByText(/Aarav is scoring reliably across 10 T20 matches/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /save as draft plan/i }));
    await waitFor(() => expect(savePlanSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(getRecsSpy).toHaveBeenCalledTimes(3));

    await user.click(await screen.findByRole('button', { name: /approve plan/i }));
    await waitFor(() => expect(approveSpy).toHaveBeenCalledWith('plan-1'));

    await user.type(screen.getByLabelText(/ask a team-level cricket analytics question/i), 'Summarize T20 form');
    await user.click(screen.getByRole('button', { name: /get team insights/i }));
    await waitFor(() => expect(teamInsightSpy).toHaveBeenCalled());
    expect(await screen.findByText(/Strong top-order run scoring\./i)).toBeInTheDocument();
  });

  it('supports side-by-side player comparison on StatisticsPage with role/sample mismatch warnings', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(statsApi, 'getTeamLeaderboard').mockResolvedValue(mockLeaderboard);
    vi.spyOn(statsApi, 'getTeamAnalytics').mockResolvedValue(mockTeamAnalytics);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    const compareSpy = vi.spyOn(statsApi, 'compareTeamPlayers').mockResolvedValue({
      team_id: 'team-1',
      team_name: 'Pulse Strikers XI',
      evaluated_format: 'T20',
      format_separated: true,
      players: [
        {
          player_id: 'p-1',
          full_name: 'Aarav Sharma',
          playing_role: 'batsman',
          status: 'active',
          matches_played: 10,
          innings_batted: 10,
          innings_bowled: 2,
          evidence_sufficiency: 'sufficient',
          batting: { total_runs: 420, batting_average: 52.5, strike_rate: 135.48 },
          bowling: { total_wickets: 1, economy_rate: 7.0 },
          fielding: {},
          recent_batting: {},
          recent_bowling: {},
          attendance_percentage: 90,
          eligible_training_sessions: 10,
        },
        {
          player_id: 'p-2',
          full_name: 'Rohan Verma',
          playing_role: 'bowler',
          status: 'injured',
          matches_played: 9,
          innings_batted: 6,
          innings_bowled: 9,
          evidence_sufficiency: 'sufficient',
          batting: { total_runs: 85, batting_average: 17.0, strike_rate: 114.86 },
          bowling: { total_wickets: 16, economy_rate: 6.52 },
          fielding: {},
          recent_batting: {},
          recent_bowling: {},
          attendance_percentage: 85,
          eligible_training_sessions: 8,
        },
      ],
      role_mismatch_warning: true,
      sample_size_mismatch_warning: true,
      caveats: ['Comparison is a coaching aid only and does not automatically rank, select, or remove players.'],
      coaching_notes: ['All compared players meet minimum sample thresholds in T20.'],
    });

    const user = userEvent.setup();
    renderWithProviders(<StatisticsPage />);

    const boxes = await screen.findAllByRole('checkbox');
    await user.click(boxes[0]);
    await user.click(boxes[1]);
    await user.click(screen.getByRole('button', { name: /compare \(2\/5\)/i }));

    await waitFor(() =>
      expect(compareSpy).toHaveBeenCalledWith('team-1', { player_ids: ['p-1', 'p-2'] }),
    );
    expect(await screen.findByText(/Different Playing Roles/i)).toBeInTheDocument();
    expect(screen.getByText(/Sample Size Disparity/i)).toBeInTheDocument();
    expect(screen.getByText(/does not automatically rank, select, or remove players/i)).toBeInTheDocument();
  });

  it('displays training plans and progress tracking on TrainingPage and PlayerDetailPage', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(mockUsers.coach);
    vi.spyOn(teamsApi, 'listTeams').mockResolvedValue([mockTeam]);
    vi.spyOn(trainingApi, 'listTrainingSessions').mockResolvedValue(mockSessions);
    vi.spyOn(playersApi, 'listTeamPlayers').mockResolvedValue(mockPlayers);
    vi.spyOn(trainingApi, 'getSessionAttendance').mockResolvedValue(mockAttendance);
    vi.spyOn(trainingApi, 'listTrainingPlans').mockResolvedValue([
      {
        plan_id: 'plan-9',
        team_id: 'team-1',
        target_type: 'player',
        player_id: 'p-1',
        target_player_ids: ['p-1'],
        title: 'Powerplay Conversion Plan',
        plan_scope: 'weekly',
        duration_days: 7,
        objectives: 'Improve boundary strike rate',
        activities: [],
        status: 'active',
        source: 'ai_generated',
        version: 1,
        created_by: 'u-coach-1',
        created_at: '2026-12-01T10:00:00Z',
        updated_at: '2026-12-02T10:00:00Z',
        linked_session_ids: ['s-1'],
        linked_sessions: [],
      },
    ]);
    vi.spyOn(trainingApi, 'getTrainingPlanProgress').mockResolvedValue({
      plan_id: 'plan-9',
      team_id: 'team-1',
      title: 'Powerplay Conversion Plan',
      plan_status: 'active',
      target_type: 'player',
      evaluated_format: 'T20',
      plan_anchor_time: '2026-12-01T10:00:00Z',
      overall_insufficient_data: false,
      player_progress: [
        {
          player_id: 'p-1',
          full_name: 'Aarav Sharma',
          playing_role: 'batsman',
          post_plan_matches: 3,
          metric_deltas: [
            {
              metric_name: 'batting_average',
              direction: 'improved',
              note: 'batting_average shifted from 30.0 to 48.0 (+18.0).',
            },
          ],
          training_execution: {
            linked_sessions_completed: 1,
            linked_sessions_total: 1,
            attendance_percentage: 100,
          },
        },
      ],
      observations: [],
      disclaimers: ['Observed metric changes and training attendance are descriptive only.'],
    });

    const user = userEvent.setup();
    renderWithProviders(<TrainingPage />);

    expect(await screen.findByText('Powerplay Conversion Plan')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /view progress/i }));
    expect(await screen.findByText(/batting_average shifted from 30.0 to 48.0/i)).toBeInTheDocument();
    expect(screen.getByText(/descriptive only/i)).toBeInTheDocument();

    vi.spyOn(playersApi, 'getPlayer').mockResolvedValue(mockPlayers[0]);
    vi.spyOn(statsApi, 'getPlayerStats').mockResolvedValue({
      matches_played: 10,
      batting: mockLeaderboard.batting[0],
      bowling: {},
      fielding: { total_dismissals: 5, catches: 5, run_outs: 0 },
      recent_performances: [],
    });
    vi.spyOn(trainingApi, 'getPlayerAttendance').mockResolvedValue({
      summary: { attendance_percentage: 100 },
      records: [],
    });
    vi.spyOn(statsApi, 'getPlayerProgress').mockResolvedValue({
      player_id: 'p-1',
      team_id: 'team-1',
      full_name: 'Aarav Sharma',
      playing_role: 'batsman',
      active_or_completed_plans_count: 1,
      recent_vs_baseline_deltas: [
        {
          metric_name: 'recent_strike_rate',
          direction: 'improved',
          note: 'recent_strike_rate shifted from 120.0 to 145.0 (+25.0).',
        },
      ],
      insufficient_data: false,
      observations: ['Aarav Sharma: post-plan sample=3 matches; improved=[batting_average].'],
      disclaimers: ['Descriptive progression note only.'],
    });

    renderWithProviders(
      <Routes>
        <Route path="/players/:playerId" element={<PlayerDetailPage />} />
      </Routes>,
      '/players/p-1',
    );
    expect(await screen.findByText(/Performance Progression & Training Plans/i)).toBeInTheDocument();
    expect(await screen.findByText(/recent_strike_rate shifted from 120.0 to 145.0/i)).toBeInTheDocument();
  });
});
