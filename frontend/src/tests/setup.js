import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';
import { resetRefreshState, setUnauthorizedHandler } from '../api/client.js';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  resetRefreshState();
  setUnauthorizedHandler(null);
  if (typeof document !== 'undefined') {
    document.cookie = 'csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
  }
  if (typeof localStorage !== 'undefined') {
    localStorage.clear();
  }
});
