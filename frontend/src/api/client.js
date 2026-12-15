import { API_BASE_URL } from '../config/env.js';
import { getCsrfToken } from '../utils/csrf.js';

export const ERROR_KINDS = {
  ENDPOINT_UNAVAILABLE: 'ENDPOINT_UNAVAILABLE',
  NOT_FOUND: 'NOT_FOUND',
  AUTH_ERROR: 'AUTH_ERROR',
  FORBIDDEN: 'FORBIDDEN',
  VALIDATION_ERROR: 'VALIDATION_ERROR',
  NETWORK_OR_SERVER: 'NETWORK_OR_SERVER',
};

const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const REFRESH_EXCLUDED_PATHS = new Set([
  '/api/v1/auth/refresh',
  '/api/v1/auth/login',
  '/api/v1/auth/register',
  '/api/v1/auth/logout',
]);

export class ApiError extends Error {
  constructor({ kind, status = 0, message, details = null, endpoint = '' }) {
    super(message);
    this.name = 'ApiError';
    this.kind = kind;
    this.status = status;
    this.details = details;
    this.endpoint = endpoint;
  }
}

let refreshPromise = null;
let unauthorizedHandler = null;

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

export function resetRefreshState() {
  refreshPromise = null;
}

async function parseBodySafe(response) {
  const contentType = response.headers?.get?.('content-type') || '';
  if (contentType.includes('application/json')) {
    try {
      return await response.json();
    } catch {
      return null;
    }
  }
  try {
    const text = await response.text();
    if (!text) return null;
    try {
      return JSON.parse(text);
    } catch {
      return { detail: text };
    }
  } catch {
    return null;
  }
}

function classifyHttpError(status, payload, path) {
  const detail = typeof payload?.detail === 'string' ? payload.detail : '';

  if (status === 401) {
    return new ApiError({
      kind: ERROR_KINDS.AUTH_ERROR,
      status,
      message: detail || 'Authentication required or session expired.',
      details: payload,
      endpoint: path,
    });
  }

  if (status === 403) {
    return new ApiError({
      kind: ERROR_KINDS.FORBIDDEN,
      status,
      message: detail || 'You do not have permission to perform this action.',
      details: payload,
      endpoint: path,
    });
  }

  if (status === 501 || status === 405 || status === 503) {
    return new ApiError({
      kind: ERROR_KINDS.ENDPOINT_UNAVAILABLE,
      status,
      message: detail || 'This backend endpoint is not yet implemented in the current phase.',
      details: payload,
      endpoint: path,
    });
  }

  if (status === 404) {
    // FastAPI emits exact { detail: "Not Found" } when a route is unregistered (unimplemented phase).
    const isUnregisteredRoute = path.startsWith('/api/v1/') && (!payload || detail === 'Not Found');
    return new ApiError({
      kind: isUnregisteredRoute ? ERROR_KINDS.ENDPOINT_UNAVAILABLE : ERROR_KINDS.NOT_FOUND,
      status,
      message: isUnregisteredRoute
        ? 'This backend API endpoint is not yet active in the running backend.'
        : detail || 'The requested resource could not be found.',
      details: payload,
      endpoint: path,
    });
  }

  if (status === 400 || status === 422) {
    return new ApiError({
      kind: ERROR_KINDS.VALIDATION_ERROR,
      status,
      message: detail || 'Please review the highlighted input errors.',
      details: payload,
      endpoint: path,
    });
  }

  return new ApiError({
    kind: ERROR_KINDS.NETWORK_OR_SERVER,
    status,
    message: detail || `Server error (${status}). Please try again.`,
    details: payload,
    endpoint: path,
  });
}

async function performSingleFlightRefresh() {
  if (!refreshPromise) {
    const headers = { 'Content-Type': 'application/json' };
    const csrf = getCsrfToken();
    if (csrf) {
      headers['X-CSRF-Token'] = csrf;
    }

    refreshPromise = fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
      method: 'POST',
      credentials: 'include',
      headers,
    })
      .then((res) => res.ok)
      .catch(() => false)
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

export async function apiRequest(path, options = {}) {
  const {
    method = 'GET',
    body,
    headers: customHeaders = {},
    _retried = false,
    skipAuthRedirect = false,
  } = options;

  const upperMethod = method.toUpperCase();
  const headers = { ...customHeaders };

  if (body !== undefined && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }

  if (MUTATING_METHODS.has(upperMethod)) {
    const csrfToken = getCsrfToken();
    if (csrfToken) {
      headers['X-CSRF-Token'] = csrfToken;
    }
  }

  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: upperMethod,
      credentials: 'include',
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (networkErr) {
    throw new ApiError({
      kind: ERROR_KINDS.NETWORK_OR_SERVER,
      status: 0,
      message: 'Unable to reach the TeamPulse backend server. Check that the API is running.',
      details: networkErr?.message || null,
      endpoint: path,
    });
  }

  if (response.status === 401) {
    const canAttemptRefresh = !_retried && !REFRESH_EXCLUDED_PATHS.has(path);
    if (canAttemptRefresh) {
      const refreshed = await performSingleFlightRefresh();
      if (refreshed) {
        return apiRequest(path, { ...options, _retried: true });
      }
    }

    if (!skipAuthRedirect && typeof unauthorizedHandler === 'function') {
      unauthorizedHandler();
    }
  }

  const payload = await parseBodySafe(response);

  if (!response.ok) {
    throw classifyHttpError(response.status, payload, path);
  }

  return payload;
}

export function normalizeList(payload) {
  if (Array.isArray(payload)) return payload;
  if (Array.isArray(payload?.items)) return payload.items;
  if (Array.isArray(payload?.data)) return payload.data;
  return [];
}
