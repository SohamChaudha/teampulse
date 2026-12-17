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

// Phase 6: Training plan lifecycle, scheduling, and progress tracking
export async function listTrainingPlans(teamId, params = {}) {
  const query = new URLSearchParams();
  if (params.player_id) query.set('player_id', params.player_id);
  if (params.status) query.set('status', params.status);
  const qs = query.toString() ? `?${query.toString()}` : '';
  const data = await apiRequest(
    `${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/training-plans${qs}`,
  );
  return normalizeList(data);
}

export function createTrainingPlan(teamId, payload) {
  return apiRequest(`${API_V1_PREFIX}/teams/${encodeURIComponent(teamId)}/training-plans`, {
    method: 'POST',
    body: payload,
  });
}

export function getTrainingPlan(planId) {
  return apiRequest(`${API_V1_PREFIX}/training-plans/${encodeURIComponent(planId)}`);
}

export function updateTrainingPlan(planId, payload) {
  return apiRequest(`${API_V1_PREFIX}/training-plans/${encodeURIComponent(planId)}`, {
    method: 'PUT',
    body: payload,
  });
}

export function approveTrainingPlan(planId) {
  return apiRequest(`${API_V1_PREFIX}/training-plans/${encodeURIComponent(planId)}/approve`, {
    method: 'POST',
  });
}

export function completeTrainingPlan(planId) {
  return apiRequest(`${API_V1_PREFIX}/training-plans/${encodeURIComponent(planId)}/complete`, {
    method: 'POST',
  });
}

export function cancelTrainingPlan(planId) {
  return apiRequest(`${API_V1_PREFIX}/training-plans/${encodeURIComponent(planId)}/cancel`, {
    method: 'POST',
  });
}

export function scheduleTrainingPlanActivity(planId, payload) {
  return apiRequest(`${API_V1_PREFIX}/training-plans/${encodeURIComponent(planId)}/schedule`, {
    method: 'POST',
    body: payload,
  });
}

export function getTrainingPlanProgress(planId, params = {}) {
  const query = new URLSearchParams();
  if (params.format) query.set('format', params.format);
  if (params.end_date) query.set('end_date', params.end_date);
  const qs = query.toString() ? `?${query.toString()}` : '';
  return apiRequest(`${API_V1_PREFIX}/training-plans/${encodeURIComponent(planId)}/progress${qs}`);
}
