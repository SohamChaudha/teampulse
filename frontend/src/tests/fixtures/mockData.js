export const mockUsers = {
  admin: {
    user_id: 'u-admin-1',
    email: 'admin@teampulse.example.com',
    full_name: 'Club Admin',
    role: 'admin',
    team_ids: ['team-1'],
    player_id: null,
    is_active: true,
  },
  manager: {
    user_id: 'u-mgr-1',
    email: 'manager@teampulse.example.com',
    full_name: 'Team Manager',
    role: 'manager',
    team_ids: ['team-1'],
    player_id: null,
    is_active: true,
  },
  coach: {
    user_id: 'u-coach-1',
    email: 'coach@teampulse.example.com',
    full_name: 'Head Coach',
    role: 'coach',
    team_ids: ['team-1'],
    player_id: null,
    is_active: true,
  },
  player: {
    user_id: 'u-player-1',
    email: 'player@teampulse.example.com',
    full_name: 'Aarav Sharma',
    role: 'player',
    team_ids: ['team-1'],
    player_id: 'p-1',
    is_active: true,
  },
};

export const mockTeam = {
  team_id: 'team-1',
  name: 'Pulse Strikers XI',
  club_or_academy: 'Metro Cricket Academy',
  sport_type: 'cricket',
  age_group_or_division: 'U-23 Premier',
  manager_user_id: 'u-mgr-1',
  coach_user_ids: ['u-coach-1'],
  season: '2026-27',
};

export const mockPlayers = [
  {
    player_id: 'p-1',
    team_id: 'team-1',
    full_name: 'Aarav Sharma',
    jersey_number: 18,
    playing_role: 'batsman',
    batting_style: 'Right-hand bat',
    bowling_style: 'Right-arm offbreak',
    status: 'active',
    career_summary: { matches: 10, runs: 420, balls_faced: 310, not_outs: 2, wickets: 1, overs_bowled: '4.0', runs_conceded: 28, catches: 5 },
  },
  {
    player_id: 'p-2',
    team_id: 'team-1',
    full_name: 'Rohan Verma',
    jersey_number: 7,
    playing_role: 'bowler',
    batting_style: 'Left-hand bat',
    bowling_style: 'Left-arm fast',
    status: 'injured',
    career_summary: { matches: 9, runs: 85, balls_faced: 74, not_outs: 1, wickets: 16, overs_bowled: '34.2', runs_conceded: 224, catches: 3 },
  },
];

export const mockMatches = [
  {
    match_id: 'm-1',
    team_id: 'team-1',
    opponent_name: 'City Warriors',
    venue: 'Central Ground',
    start_time: '2026-12-22T14:00:00Z',
    end_time: '2026-12-22T18:00:00Z',
    format: 'T20',
    status: 'scheduled',
    result_type: null,
    team_score: null,
    opponent_score: null,
  },
  {
    match_id: 'm-2',
    team_id: 'team-1',
    opponent_name: 'Royal Challengers Academy',
    venue: 'University Oval',
    start_time: '2026-12-05T10:00:00Z',
    end_time: '2026-12-05T14:00:00Z',
    format: 'T20',
    status: 'completed',
    result_type: 'win',
    team_score: 174,
    team_wickets: 5,
    opponent_score: 158,
    opponent_wickets: 8,
    winning_margin: '16 runs',
  },
];

export const mockMatchSquad = [
  {
    match_id: 'm-2',
    player_id: 'p-1',
    full_name: 'Aarav Sharma',
    playing_role: 'batsman',
    is_playing_xi: true,
    selection_role: 'Captain',
    created_at: '2026-12-05T09:00:00Z',
  },
];

export const mockMatchScorecard = [
  {
    performance_id: 'perf-1',
    match_id: 'm-2',
    player_id: 'p-1',
    player_name: 'Aarav Sharma',
    team_id: 'team-1',
    innings_number: 1,
    batting_status: 'batted',
    runs_scored: 68,
    balls_faced: 44,
    fours: 7,
    sixes: 2,
    dismissal_status: 'caught',
    strike_rate: 154.55,
    bowling_status: 'did_not_bowl',
    legal_deliveries: 0,
    overs_bowled: '0.0',
    runs_conceded: 0,
    wickets_taken: 0,
    maidens: 0,
    economy_rate: null,
    catches: 1,
    run_outs: 0,
    stumpings: 0,
  },
];

export const mockSessions = [
  {
    session_id: 's-1',
    team_id: 'team-1',
    title: 'Powerplay Batting Nets',
    training_type: 'batting',
    venue: 'Main Turf Nets',
    start_time: '2026-12-18T16:00:00Z',
    end_time: '2026-12-18T18:00:00Z',
    status: 'scheduled',
    description: 'Focus on strike rotation against spin.',
    scheduled_player_ids: ['p-1', 'p-2'],
  },
];

export const mockAttendance = [
  { session_id: 's-1', player_id: 'p-1', status: 'present', remarks: '' },
  { session_id: 's-1', player_id: 'p-2', status: 'excused', remarks: 'Rehab checkup' },
];

export const mockLeaderboard = {
  team_id: 'team-1',
  batting: [
    { player_id: 'p-1', full_name: 'Aarav Sharma', matches: 10, innings_played: 10, runs: 420, balls_faced: 310, not_outs: 2, average: 52.5, strike_rate: 135.48, highest_score: 92 },
    { player_id: 'p-2', full_name: 'Rohan Verma', matches: 9, innings_played: 6, runs: 85, balls_faced: 74, not_outs: 1, average: 17.0, strike_rate: 114.86, highest_score: 28 },
  ],
  bowling: [
    { player_id: 'p-2', full_name: 'Rohan Verma', matches: 9, innings_bowled: 9, overs_bowled: '34.2', wickets: 16, runs_conceded: 224, economy: 6.52, best_bowling: '4/18' },
    { player_id: 'p-1', full_name: 'Aarav Sharma', matches: 10, innings_bowled: 2, overs_bowled: '4.0', wickets: 1, runs_conceded: 28, economy: 7.0, best_bowling: '1/14' },
  ],
};

export const mockTeamAnalytics = {
  team_id: 'team-1',
  team_name: 'Pulse Strikers XI',
  total_players: 2,
  active_players: 1,
  injured_players: 1,
  inactive_players: 0,
  matches_played: 1,
  matches_won: 1,
  matches_lost: 0,
  matches_tied: 0,
  matches_drawn: 0,
  matches_no_result: 0,
  decided_matches: 1,
  win_percentage: 100.0,
  upcoming_matches: 1,
  upcoming_training_sessions: 1,
  training_attendance_summary: { attendance_percentage: 100.0 },
  top_run_scorers: mockLeaderboard.batting,
  leading_wicket_takers: mockLeaderboard.bowling,
};

export const mockRecommendations = [
  {
    recommendation_id: 'rec-1',
    player_id: 'p-1',
    focus_timeframe: '2-Week Batting Block',
    model_used: 'gemini-2.5-flash',
    created_at: '2026-12-14T10:00:00Z',
    analysis_summary: 'Strong boundary percentage in powerplay; work on rotating strike in overs 7–14.',
    strengths: ['High strike rate against pace'],
    weaknesses: ['Dot-ball percentage against left-arm spin'],
    drills: [{ name: 'Single-gap sweep drill', description: '20-minute net session targeting deep square.' }],
  },
];
