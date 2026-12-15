import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

export function analyzePlayerPerformance(playerId, payload = {}) {
  return apiRequest(`${API_V1_PREFIX}/ai/players/${encodeURIComponent(playerId)}/analyze`, {
    method: 'POST',
    body: payload,
  });
}

export async function getPlayerRecommendations(playerId) {
  const data = await apiRequest(
    `${API_V1_PREFIX}/ai/players/${encodeURIComponent(playerId)}/recommendations`,
  );
  return normalizeList(data);
}

export function queryTeamInsights(teamId, payload) {
  return apiRequest(`${API_V1_PREFIX}/ai/teams/${encodeURIComponent(teamId)}/insights`, {
    method: 'POST',
    body: payload,
  });
}
