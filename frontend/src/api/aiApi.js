import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

// Phase 5: ADK conversational assistant & confirmation endpoints
export async function listConversations(teamId) {
  const qs = teamId ? `?team_id=${encodeURIComponent(teamId)}` : '';
  const data = await apiRequest(`${API_V1_PREFIX}/ai/conversations${qs}`);
  return normalizeList(data);
}

export function createConversation({ team_id, title, timezone }) {
  return apiRequest(`${API_V1_PREFIX}/ai/conversations`, {
    method: 'POST',
    body: { team_id, title, timezone },
  });
}

export function getConversation(conversationId) {
  return apiRequest(`${API_V1_PREFIX}/ai/conversations/${encodeURIComponent(conversationId)}`);
}

export function sendConversationMessage(conversationId, content) {
  return apiRequest(
    `${API_V1_PREFIX}/ai/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: 'POST',
      body: { content },
    },
  );
}

export function deleteConversation(conversationId) {
  return apiRequest(`${API_V1_PREFIX}/ai/conversations/${encodeURIComponent(conversationId)}`, {
    method: 'DELETE',
  });
}

export function confirmAiAction(actionId) {
  return apiRequest(`${API_V1_PREFIX}/ai/actions/${encodeURIComponent(actionId)}/confirm`, {
    method: 'POST',
  });
}

export function rejectAiAction(actionId) {
  return apiRequest(`${API_V1_PREFIX}/ai/actions/${encodeURIComponent(actionId)}/reject`, {
    method: 'POST',
  });
}

// Phase 6: Personalized player analysis & insights (pending backend Phase 6)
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
