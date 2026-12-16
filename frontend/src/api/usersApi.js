import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest, normalizeList } from './client.js';

export async function listUsers({ role, activeOnly = true } = {}) {
  const query = new URLSearchParams();
  if (role) query.set('role', role);
  if (activeOnly !== undefined) query.set('active_only', String(activeOnly));
  const qs = query.toString() ? `?${query.toString()}` : '';
  const data = await apiRequest(`${API_V1_PREFIX}/users${qs}`);
  return normalizeList(data);
}
