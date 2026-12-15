import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

export async function listTeamPlayers(teamId, params = {}) {
  const query = new URLSearchParams();
  if (params.role) query.set('playing_role', params.role);
  if (params.status) query.set('status', params.status);
  const qs = query.toString() ? `?${query.toString()}` : '';
  const data = await apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/players${qs}`);
  return normalizeList(data);
}

export function getPlayer(playerId) {
  return apiRequest(`${API_V1_PREFIX}/players/${encodeURIComponent(playerId)}`);
}

export function createPlayer(teamId, payload) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/players`, {
    method: 'POST',
    body: payload,
  });
}

export function updatePlayer(playerId, payload) {
  return apiRequest(`${API_V1_PREFIX}/players/${encodeURIComponent(playerId)}`, {
    method: 'PUT',
    body: payload,
  });
}

export function removeOrArchivePlayer(playerId) {
  return apiRequest(`${API_V1_PREFIX}/players/${encodeURIComponent(playerId)}`, {
    method: 'DELETE',
  });
}
