import { describe, expect, it, vi } from 'vitest';
import { ApiError, apiRequest, ERROR_KINDS, setUnauthorizedHandler } from '../api/client.js';

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('apiRequest client', () => {
  it('sends credentials: include and attaches X-CSRF-Token only on mutating methods', async () => {
    document.cookie = 'csrf_token=csrf-abc-123; path=/';
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { ok: true }));
    vi.stubGlobal('fetch', fetchMock);

    await apiRequest('/api/v1/teams', { method: 'GET' });
    expect(fetchMock.mock.calls[0][1].credentials).toBe('include');
    expect(fetchMock.mock.calls[0][1].headers['X-CSRF-Token']).toBeUndefined();

    await apiRequest('/api/v1/teams', { method: 'POST', body: { name: 'Strikers' } });
    expect(fetchMock.mock.calls[1][1].credentials).toBe('include');
    expect(fetchMock.mock.calls[1][1].headers['X-CSRF-Token']).toBe('csrf-abc-123');
  });

  it('deduplicates simultaneous 401 refresh calls and retries each failed request once', async () => {
    document.cookie = 'csrf_token=csrf-xyz; path=/';
    const callCounts = { players: 0, matches: 0, training: 0, refresh: 0 };

    const fetchMock = vi.fn(async (url) => {
      if (url.endsWith('/api/v1/auth/refresh')) {
        callCounts.refresh += 1;
        return jsonResponse(200, { status: 'refreshed' });
      }
      if (url.endsWith('/players')) {
        callCounts.players += 1;
        return callCounts.players === 1 ? jsonResponse(401, { detail: 'Expired' }) : jsonResponse(200, []);
      }
      if (url.endsWith('/matches')) {
        callCounts.matches += 1;
        return callCounts.matches === 1 ? jsonResponse(401, { detail: 'Expired' }) : jsonResponse(200, []);
      }
      if (url.endsWith('/sessions')) {
        callCounts.training += 1;
        return callCounts.training === 1 ? jsonResponse(401, { detail: 'Expired' }) : jsonResponse(200, []);
      }
      return jsonResponse(404, { detail: 'Not Found' });
    });
    vi.stubGlobal('fetch', fetchMock);

    const results = await Promise.all([
      apiRequest('/api/v1/teams/t1/players'),
      apiRequest('/api/v1/teams/t1/matches'),
      apiRequest('/api/v1/teams/t1/training/sessions'),
    ]);

    expect(results).toEqual([[], [], []]);
    expect(callCounts.refresh).toBe(1);
    expect(callCounts.players).toBe(2);
    expect(callCounts.matches).toBe(2);
    expect(callCounts.training).toBe(2);
  });

  it('retries at most once on 401 and does not recursively refresh /auth/refresh', async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);

    const fetchMock = vi.fn(async (url) => {
      if (url.endsWith('/api/v1/auth/refresh')) {
        return jsonResponse(200, { status: 'refreshed' });
      }
      return jsonResponse(401, { detail: 'Still unauthorized' });
    });
    vi.stubGlobal('fetch', fetchMock);

    await expect(apiRequest('/api/v1/teams')).rejects.toMatchObject({
      kind: ERROR_KINDS.AUTH_ERROR,
      status: 401,
    });
    expect(fetchMock).toHaveBeenCalledTimes(3); // initial + 1 refresh + 1 retry
    expect(onUnauthorized).toHaveBeenCalledTimes(1);

    fetchMock.mockClear();
    onUnauthorized.mockClear();
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: 'Refresh expired' }));

    // Calling /auth/refresh directly on 401 must NOT trigger another refresh call
    await expect(apiRequest('/api/v1/auth/refresh', { method: 'POST' })).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('classifies unavailable endpoint, missing resource 404, 403 forbidden, 503 service unavailable, and network/server errors', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(404, { detail: 'Not Found' }))
        .mockResolvedValueOnce(jsonResponse(501, { detail: 'Not Implemented' }))
        .mockResolvedValueOnce(jsonResponse(404, { detail: 'Player not found' }))
        .mockResolvedValueOnce(jsonResponse(403, { detail: 'Forbidden' }))
        .mockResolvedValueOnce(jsonResponse(503, { detail: 'AI assistant could not complete the request at this time.' }))
        .mockRejectedValueOnce(new TypeError('Failed to fetch')),
    );

    await expect(apiRequest('/api/v1/players/p-1')).rejects.toMatchObject({
      kind: ERROR_KINDS.ENDPOINT_UNAVAILABLE,
    });
    await expect(apiRequest('/api/v1/ai/players/p-1/analyze', { method: 'POST' })).rejects.toMatchObject({
      kind: ERROR_KINDS.ENDPOINT_UNAVAILABLE,
    });
    await expect(apiRequest('/api/v1/players/missing')).rejects.toMatchObject({
      kind: ERROR_KINDS.NOT_FOUND,
    });
    await expect(apiRequest('/api/v1/teams/t1/players', { method: 'POST', body: {} })).rejects.toMatchObject({
      kind: ERROR_KINDS.FORBIDDEN,
    });
    await expect(
      apiRequest('/api/v1/ai/conversations/conv-1/messages', { method: 'POST', body: { content: 'Hi' } }),
    ).rejects.toMatchObject({
      kind: ERROR_KINDS.NETWORK_OR_SERVER,
      status: 503,
      message: 'AI assistant could not complete the request at this time.',
    });
    await expect(apiRequest('/health')).rejects.toMatchObject({
      kind: ERROR_KINDS.NETWORK_OR_SERVER,
    });
  });
});
