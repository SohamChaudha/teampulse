import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

export async function listTrainingSessions(teamId) {
  const data = await apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/training/sessions`);
  return normalizeList(data);
}

export function createTrainingSession(teamId, payload) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/training/sessions`, {
    method: 'POST',
    body: payload,
  });
}

export async function getSessionAttendance(sessionId) {
  const data = await apiRequest(
    `${API_V1_PREFIX}/training/sessions/${encodeURIComponent(sessionId)}/attendance`,
  );
  return normalizeList(data);
}

export function markSessionAttendance(sessionId, payload) {
  return apiRequest(
    `${API_V1_PREFIX}/training/sessions/${encodeURIComponent(sessionId)}/attendance`,
    {
      method: 'PUT',
      body: payload,
    },
  );
}

export async function getPlayerAttendance(playerId) {
  const data = await apiRequest(
    `${API_V1_PREFIX}/players/${encodeURIComponent(playerId)}/attendance`,
  );
  return normalizeList(data);
}
