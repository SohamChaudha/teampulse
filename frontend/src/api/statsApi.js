import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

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

export function getPlayerStats(playerId) {
  return apiRequest(`${API_V1_PREFIX}/players/${encodeURIComponent(playerId)}/stats`);
}

export function getTeamLeaderboard(teamId) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/stats/leaderboard`);
}
