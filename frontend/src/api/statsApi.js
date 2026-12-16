import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

function buildFilterQuery(params = {}) {
  const query = new URLSearchParams();
  if (params.format) query.set('format', params.format);
  if (params.start_date) query.set('start_date', params.start_date);
  if (params.end_date) query.set('end_date', params.end_date);
  if (params.recent_innings) query.set('recent_innings', String(params.recent_innings));
  const qs = query.toString();
  return qs ? `?${qs}` : '';
}

export async function getMatchStats(matchId) {
  const data = await apiRequest(`${API_V1_PREFIX}/matches/${encodeURIComponent(matchId)}/stats`);
  return normalizeList(data);
}

export function upsertPlayerMatchStats(matchId, playerId, payload) {
  return apiRequest(
    `${API_V1_PREFIX}/matches/${encodeURIComponent(matchId)}/stats/${encodeURIComponent(playerId)}`,
    {
      method: 'PUT',
      body: payload,
    },
  );
}

export function getPlayerStats(playerId, params = {}) {
  return apiRequest(`${API_V1_PREFIX}/players/${encodeURIComponent(playerId)}/stats${buildFilterQuery(params)}`);
}

export function getTeamLeaderboard(teamId, params = {}) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/stats/leaderboard${buildFilterQuery(params)}`);
}

export function getTeamAnalytics(teamId, params = {}) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/analytics${buildFilterQuery(params)}`);
}
