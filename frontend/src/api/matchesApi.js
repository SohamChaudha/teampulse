import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

export async function listTeamMatches(teamId, params = {}) {
  const query = new URLSearchParams();
  if (params.status) query.set('status', params.status);
  const qs = query.toString() ? `?${query.toString()}` : '';
  const data = await apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/matches${qs}`);
  return normalizeList(data);
}

export function getMatch(matchId) {
  return apiRequest(`${API_V1_PREFIX}/matches/${encodeURIComponent(matchId)}`);
}

export function createMatch(teamId, payload) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/matches`, {
    method: 'POST',
    body: payload,
  });
}

export function updateMatch(matchId, payload) {
  return apiRequest(`${API_V1_PREFIX}/matches/${encodeURIComponent(matchId)}`, {
    method: 'PUT',
    body: payload,
  });
}

export function deleteMatch(matchId) {
  return apiRequest(`${API_V1_PREFIX}/matches/${encodeURIComponent(matchId)}`, {
    method: 'DELETE',
  });
}
