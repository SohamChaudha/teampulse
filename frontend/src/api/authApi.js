import { API_V1_PREFIX } from '../config/env.js';
import { apiRequest } from './client.js';

export function registerUser({ full_name, email, password }) {
  return apiRequest(`${API_V1_PREFIX}/auth/register`, {
    method: 'POST',
    body: { full_name, email, password },
    skipAuthRedirect: true,
  });
}

export function loginUser({ email, password }) {
  return apiRequest(`${API_V1_PREFIX}/auth/login`, {
    method: 'POST',
    body: { email, password },
    skipAuthRedirect: true,
  });
}

export function refreshSession() {
  return apiRequest(`${API_V1_PREFIX}/auth/refresh`, {
    method: 'POST',
    skipAuthRedirect: true,
  });
}

export function logoutUser() {
  return apiRequest(`${API_V1_PREFIX}/auth/logout`, {
    method: 'POST',
    skipAuthRedirect: true,
  });
}

export function getCurrentUser() {
  return apiRequest(`${API_V1_PREFIX}/auth/me`, {
    skipAuthRedirect: true,
  });
}
