import * as Crypto from 'expo-crypto';
import { Platform } from 'react-native';

import { APP_VERSION } from '../config';
import { useSession } from '../store/session';

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: Record<string, string> = {},
  ) {
    super(message);
  }
}

export const isOffline = (error: unknown) => error instanceof ApiError && (error.status === 0 || error.status >= 500);

export type Method = 'GET' | 'POST' | 'PATCH' | 'DELETE';
type Options = { key?: string; timeout?: number };

export const deviceInfo = () => ({ name: `KachCare on ${Platform.OS === 'ios' ? 'iPhone' : 'Android'}`, platform: Platform.OS, app_version: APP_VERSION });

/** One call to /api/v1. Throws ApiError; status 0 means the server could not be reached. */
export async function send<T>(method: Method, path: string, body?: object | FormData, options: Options = {}): Promise<T> {
  const { server, token } = useSession.getState();
  const headers: Record<string, string> = { Accept: 'application/json', 'X-KachVet-Client': `mobile/${APP_VERSION}` };
  if (token) headers.Authorization = `Bearer ${token}`;
  const form = typeof FormData !== 'undefined' && body instanceof FormData;
  if (method !== 'GET' && !form) headers['Content-Type'] = 'application/json';
  if (method === 'POST') headers['Idempotency-Key'] = options.key ?? Crypto.randomUUID();

  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), options.timeout ?? (form ? 90000 : 20000));
  let response: Response;
  try {
    response = await fetch(`${server}/api/v1${path}`, {
      method,
      headers,
      signal: abort.signal,
      body: method === 'GET' ? undefined : form ? (body as FormData) : JSON.stringify(body ?? {}),
    });
  } catch {
    throw new ApiError(0, 'offline', "Can't reach KachCare. Check your connection.");
  } finally {
    clearTimeout(timer);
  }

  const payload = await response.json().catch(() => null);
  if (!response.ok || !payload || payload.error) {
    const error = payload?.error ?? {};
    // a signed-in token the server no longer accepts ends the session on this phone
    if (response.status === 401 && token) useSession.getState().expire();
    throw new ApiError(response.status || 500, error.code ?? 'server_error', error.message ?? 'Something went wrong.', error.fields);
  }
  return payload.data as T;
}

/** A private file (photo, document) needs the same token as the API. */
export function fileSource(path: string) {
  const { server, token } = useSession.getState();
  return { uri: `${server}${path}`, headers: token ? { Authorization: `Bearer ${token}` } : undefined };
}
