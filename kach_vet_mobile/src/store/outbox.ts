import * as Crypto from 'expo-crypto';
import { create } from 'zustand';

import { ApiError, isOffline, send } from '../api/client';
import { Body, CACHED, clashes, overlay, Queued, ruleFor } from './rules';
import { load, save } from './storage';

type Outbox = { items: Queued[]; sent: number };
export const useOutbox = create<Outbox>(() => ({ items: [], sent: 0 }));

const commit = async (items: Queued[]) => {
  useOutbox.setState({ items });
  await save('outbox', items);
};

export async function restoreOutbox() {
  useOutbox.setState({ items: await load<Queued[]>('outbox', []) });
}

/** A read that falls back to what is on the phone. */
export async function read<T>(path: string): Promise<T> {
  if (!CACHED.test(path)) return send<T>('GET', path);
  let data: T;
  try {
    data = await send<T>('GET', path);
    save(`answer_${path}`, data);
  } catch (error) {
    if (!isOffline(error)) throw error;
    const kept = await load<T | undefined>(`answer_${path}`, undefined);
    // a day that was never looked at has no record we know of; the form opens empty
    if (kept !== undefined) data = kept;
    else if (/\/records\?date=/.test(path)) data = null as T;
    else throw error;
  }
  return overlay(path, data, useOutbox.getState().items);
}

/** A write. Without a connection the routine ones wait; the answer then has `queued: true`. */
export async function write<T>(method: 'POST' | 'PATCH', path: string, body: Body, base?: Body | null): Promise<T & { queued?: boolean }> {
  const key = Crypto.randomUUID();
  try {
    return (await send<T>(method, path, body, { key })) as T & { queued?: boolean };
  } catch (error) {
    if (!ruleFor(method, path) || !(error instanceof ApiError) || error.status !== 0) throw error;
    const item: Queued = { id: key, key, method, path, body, base, status: 'waiting' };
    await commit([...useOutbox.getState().items, item]);
    return { queued: true } as T & { queued?: boolean };
  }
}

let flushing = false;

/** Send what is waiting, oldest first. Stops at the first sign of no connection. */
export async function flush() {
  if (flushing) return;
  flushing = true;
  try {
    for (const item of useOutbox.getState().items.filter((i) => i.status === 'waiting')) {
      const rule = ruleFor(item.method, item.path);
      let result: Queued | null = null;
      try {
        const check = !item.body.confirm && rule?.check?.(item.path, item.body);
        if (check && clashes(item, await send<Body | null>('GET', check)).length) {
          result = { ...item, status: 'clash', message: 'This was also changed somewhere else.' };
        } else {
          await send(item.method, item.path, item.body, { key: item.key });
        }
      } catch (error) {
        if (isOffline(error)) return;
        const e = error as ApiError;
        if (e.status === 401) return;
        result = { ...item, status: e.code === 'confirm_required' ? 'confirm' : 'rejected', message: e.message };
      }
      const items = useOutbox.getState().items.filter((i) => i.id !== item.id);
      await commit(result ? [...items, result] : items);
      if (!result) useOutbox.setState((s) => ({ sent: s.sent + 1 }));
    }
  } finally {
    flushing = false;
  }
}

/** The person's answer to a change that could not be sent. */
export async function resolve(id: string, keepMine: boolean) {
  const items = useOutbox.getState().items;
  await commit(
    keepMine
      ? items.map((i) => (i.id === id ? { ...i, status: 'waiting', key: Crypto.randomUUID(), body: { ...i.body, confirm: true } } : i))
      : items.filter((i) => i.id !== id),
  );
  if (keepMine) await flush();
}
