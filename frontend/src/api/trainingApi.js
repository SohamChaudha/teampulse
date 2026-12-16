import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

export async function listTrainingSessions(teamId, params = {}) {
  const query = new URLSearchParams();
  if (params.status) query.set('status', params.status);
  if (params.training_type) query.set('training_type', params.training_type);
  if (params.start_date) query.set('start_date', params.start_date);
  if (params.end_date) query.set('end_date', params.end_date);
  const qs = query.toString() ? `?${query.toString()}` : '';
  const data = await apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/training/sessions${qs}`);
  return normalizeList(data);
}

export function createTrainingSession(teamId, payload) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/training/sessions`, {
    method: 'POST',
    body: payload,
  });
}

export function updateTrainingSession(sessionId, payload) {
  return apiRequest(`${API_V1_PREFIX}/training/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'PUT',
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

export function getPlayerAttendance(playerId, params = {}) {
  const query = new URLSearchParams();
  if (params.start_date) query.set('start_date', params.start_date);
  if (params.end_date) query.set('end_date', params.end_date);
  const qs = query.toString() ? `?${query.toString()}` : '';
  return apiRequest(
    `${API_V1_PREFIX}/players/${encodeURIComponent(playerId)}/attendance${qs}`,
  );
}
