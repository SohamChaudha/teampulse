export const mockUsers = {
  admin: {
    user_id: 'u-admin-1',
    email: 'admin@teampulse.test',
    full_name: 'Club Admin',
    role: 'admin',
    team_ids: ['team-1'],
    player_id: null,
    is_active: true,
  },
  manager: {
    user_id: 'u-mgr-1',
    email: 'manager@teampulse.test',
    full_name: 'Team Manager',
    role: 'manager',
    team_ids: ['team-1'],
    player_id: null,
    is_active: true,
  },
  coach: {
    user_id: 'u-coach-1',
    email: 'coach@teampulse.test',
    full_name: 'Head Coach',
    role: 'coach',
    team_ids: ['team-1'],
    player_id: null,
    is_active: true,
  },
  player: {
    user_id: 'u-player-1',
    email: 'player@teampulse.test',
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
    career_summary: { matches: 10, runs: 420, balls_faced: 310, not_outs: 2, wickets: 1, overs_bowled: 4, runs_conceded: 28, catches: 5 },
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
    career_summary: { matches: 9, runs: 85, balls_faced: 74, not_outs: 1, wickets: 16, overs_bowled: 34.2, runs_conceded: 224, catches: 3 },
  },
];

export const mockMatches = [
  {
    match_id: 'm-1',
    team_id: 'team-1',
    opponent_name: 'City Warriors',
    venue: 'Central Ground',
    match_date: '2026-12-22T14:00:00Z',
    format: 'T20',
    status: 'scheduled',
    result: null,
    team_score: null,
    opponent_score: null,
  },
  {
    match_id: 'm-2',
    team_id: 'team-1',
    opponent_name: 'Royal Challengers Academy',
    venue: 'University Oval',
    match_date: '2026-12-05T10:00:00Z',
    format: 'T20',
    status: 'completed',
    result: 'won',
    team_score: '174/5 (20.0)',
    opponent_score: '158/8 (20.0)',
  },
];

export const mockMatchScorecard = [
  {
    match_id: 'm-2',
    player_id: 'p-1',
    player_name: 'Aarav Sharma',
    batting: { runs: 68, balls: 44, fours: 7, sixes: 2, not_out: false, dismissal: 'c Patel b Khan' },
    bowling: { overs: 0, maidens: 0, runs_conceded: 0, wickets: 0 },
    fielding: { catches: 1, run_outs: 0, stumpings: 0 },
  },
];

export const mockSessions = [
  {
    session_id: 's-1',
    team_id: 'team-1',
    title: 'Powerplay Batting Nets',
    focus_area: 'batting',
    session_date: '2026-12-18T16:00:00Z',
    location: 'Main Turf Nets',
    coach_notes: 'Focus on strike rotation against spin.',
  },
];

export const mockAttendance = [
  { session_id: 's-1', player_id: 'p-1', status: 'present', remarks: '' },
  { session_id: 's-1', player_id: 'p-2', status: 'excused', remarks: 'Rehab checkup' },
];

export const mockLeaderboard = {
  batting: [
    { player_id: 'p-1', full_name: 'Aarav Sharma', matches: 10, runs: 420, balls_faced: 310, not_outs: 2 },
    { player_id: 'p-2', full_name: 'Rohan Verma', matches: 9, runs: 85, balls_faced: 74, not_outs: 1 },
  ],
  bowling: [
    { player_id: 'p-2', full_name: 'Rohan Verma', matches: 9, overs_bowled: 34.2, wickets: 16, runs_conceded: 224 },
    { player_id: 'p-1', full_name: 'Aarav Sharma', matches: 10, overs_bowled: 4, wickets: 1, runs_conceded: 28 },
  ],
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
