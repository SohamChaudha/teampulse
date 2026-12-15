import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

export async function listTeams() {
  const data = await apiRequest(`${API_V1_PREFIX}/teams`);
  return normalizeList(data);
}

export function getTeam(teamId) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}`);
}

export function createTeam(payload) {
  return apiRequest(`${API_V1_PREFIX}/teams`, {
    method: 'POST',
    body: payload,
  });
}

export function updateTeam(teamId, payload) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}`, {
    method: 'PUT',
    body: payload,
  });
}
