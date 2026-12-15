/**
 * Read the non-HttpOnly csrf_token cookie set by the backend for Double-Submit CSRF protection.
 */
export function getCsrfToken() {
  if (typeof document === 'undefined' || !document.cookie) {
    return '';
  }

  const cookies = document.cookie.split(';');
  for (const cookie of cookies) {
    const [rawName, ...rest] = cookie.trim().split('=');
    if (rawName === 'csrf_token') {
      return decodeURIComponent(rest.join('='));
    }
  }
  return '';
}
