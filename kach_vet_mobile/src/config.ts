import Constants from 'expo-constants';

export const APP_VERSION = Constants.expoConfig?.version ?? '1.0.0';

/**
 * Where the Odoo server is. Set EXPO_PUBLIC_API_URL for a real server; in development it falls back
 * to the computer that is serving the app (Odoo's usual port), which a phone on the same network reaches.
 */
export function defaultServer(): string {
  const set = process.env.EXPO_PUBLIC_API_URL;
  if (set) return set.replace(/\/+$/, '');
  const host = Constants.expoConfig?.hostUri?.split(':')[0];
  return host ? `http://${host}:8069` : '';
}
