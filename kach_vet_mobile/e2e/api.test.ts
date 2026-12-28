/**
 * The app's own client and offline code against a running server. Skipped unless these are set:
 * KACH_VET_E2E_URL, KACH_VET_E2E_EMAIL, KACH_VET_E2E_PASSWORD (a test customer; it creates and removes a reminder).
 * Pro mode also needs KACH_VET_E2E_PRO_EMAIL (a test vet with the same password and a claimed case; it leaves an internal note).
 */
import { send } from '../src/api/client';
import type { AiChat, AiChats, Call, Case, ProCase, ProOptions, ProRow, ProSummary, DistributorOrder, DistributorOrders, Reminder, ReminderPage, SignedIn } from '../src/api/types';
import { flush, read, useOutbox, write } from '../src/store/outbox';
import { useSession } from '../src/store/session';

jest.mock('react-native', () => ({ Platform: { OS: 'android' } }));
jest.mock('../src/config', () => ({ APP_VERSION: '1.0.0', defaultServer: () => '' }));
jest.mock('expo-secure-store', () => ({ getItemAsync: async () => null, setItemAsync: async () => {}, deleteItemAsync: async () => {} }));
jest.mock('expo-crypto', () => ({ randomUUID: () => require('crypto').randomUUID() }));
jest.mock('expo-sqlite/kv-store', () => {
  const kept = new Map<string, string>();
  return {
    getItem: async (k: string) => kept.get(k) ?? null,
    setItem: async (k: string, v: string) => void kept.set(k, v),
    removeItem: async (k: string) => void kept.delete(k),
    getAllKeys: async () => [...kept.keys()],
  };
});

const { KACH_VET_E2E_URL: url, KACH_VET_E2E_EMAIL: email, KACH_VET_E2E_PASSWORD: password } = process.env;
const live = url && email && password ? describe : describe.skip;

live('against a running server', () => {
  beforeAll(async () => {
    useSession.getState().setServer(url!);
    const result = await send<SignedIn>('POST', '/auth/login', { email, password, device: { name: 'e2e', platform: 'android' } });
    await useSession.getState().signIn(result.access_token, result.user);
  }, 30000);

  afterAll(async () => {
    await send('POST', '/auth/logout');
    useSession.getState().expire();
  });

  test('every screen’s reads answer', async () => {
    const paths = ['/me', '/config', '/home', '/animals', '/farms?limit=100', '/states', '/reminders?tab=upcoming&limit=100',
      '/reminders?tab=done&limit=100', '/reminders/subjects', '/notifications', '/notifications/unread-count', '/products?', '/articles?',
      '/products?saved=1', '/consultations?tab=open', '/consultations?tab=closed', '/consultations/options', '/me/profile',
      '/me/preferences', '/me/sessions', '/me/deleted', '/distributors'];
    for (const path of paths) await expect(read(path).then(() => path)).resolves.toBe(path);

    const animals = await read<{ items: { id: number; species_id: number }[] }>('/animals');
    for (const a of animals.items.slice(0, 1)) {
      await read(`/animals/${a.id}`);
      await read(`/animals/${a.id}/events`);
      await read(`/species/${a.species_id}/products`);
    }
    const farms = await read<{ items: { id: number }[] }>('/farms?limit=100');
    for (const f of farms.items.slice(0, 1)) {
      const farm = await read<{ units: { id: number; species_id: number }[] }>(`/farms/${f.id}`);
      await read(`/farms/${f.id}/members`);
      for (const u of farm.units.slice(0, 1)) {
        await read(`/programmes?species=${u.species_id}&purpose=`);
        for (const tail of ['', '/stats?days=30', '/records', '/events']) await read(`/units/${u.id}${tail}`);
      }
    }
  }, 60000);

  test('the assistant: ask, answer, rate, hand to a vet', async () => {
    if (!(await send<{ user: { assistant?: boolean } }>('GET', '/me')).user.assistant) return; // closed on this server
    const chat = await send<AiChat>('POST', '/assistant/chats', { text: 'E2E: my birds cannot stand' });
    expect(chat).toMatchObject({ waiting: true, emergency: true });
    const done = await send<AiChat>('POST', `/assistant/chats/${chat.id}/answer`, {}, { timeout: 40000 });
    const reply = done.messages.at(-1)!;
    expect(reply.author).toBe('assistant');
    expect(done.left).toBe((await send<AiChats>('GET', '/assistant/chats')).left);
    expect(await send('POST', `/assistant/messages/${reply.id}/feedback`, { helpful: true })).toMatchObject({ feedback: 'up' });
    const { case_id } = await send<{ case_id: number }>('POST', `/assistant/chats/${chat.id}/case`);
    expect((await send<Case>('GET', `/consultations/${case_id}`)).description).toContain('cannot stand');
    await send('DELETE', `/consultations/${case_id}`);
  }, 60000);

  test('a change made without a connection is sent afterwards', async () => {
    const name = `E2E offline ${Date.now()}`;
    useSession.getState().setServer('http://127.0.0.1:9');
    const result = await write('POST', '/reminders', { type: 'other', name, date: '2027-12-01', time: '07:00', repeat: 'none' });
    expect(result.queued).toBe(true);
    expect(useOutbox.getState().items).toHaveLength(1);

    useSession.getState().setServer(url!);
    await flush();
    expect(useOutbox.getState().items).toHaveLength(0);
    const page = await send<ReminderPage>('GET', '/reminders?tab=upcoming&limit=100');
    const sent = page.items.filter((r: Reminder) => r.name === name);
    expect(sent).toHaveLength(1);
    await send('DELETE', `/reminders/${sent[0].id}`);
  }, 60000);
});

const { KACH_VET_E2E_PRO_EMAIL: pro } = process.env;

(url && pro && password ? describe : describe.skip)('Pro mode against a running server', () => {
  beforeAll(async () => {
    useSession.getState().setServer(url!);
    const result = await send<SignedIn>('POST', '/auth/login', { email: pro, password, device: { name: 'e2e', platform: 'android' } });
    expect(result.user.pro).toBe(true);
    await useSession.getState().signIn(result.access_token, result.user);
  }, 30000);

  afterAll(async () => {
    await send('POST', '/auth/logout');
    useSession.getState().expire();
  });

  test('queues, a case and an internal note', async () => {
    const summary = await send<ProSummary>('GET', '/pro/summary');
    expect(typeof summary.kpis.open).toBe('number');
    expect((await send<ProOptions>('GET', '/pro/options')).outcomes.length).toBeGreaterThan(0);
    for (const queue of ['new', 'mine', 'awaiting', 'appointments', 'resolved']) await send('GET', `/pro/queue?queue=${queue}`);

    const { items } = await send<{ items: ProRow[] }>('GET', '/pro/queue?queue=mine');
    expect(items.length).toBeGreaterThan(0); // the test vet needs one claimed case
    const path = `/pro/cases/${items[0].id}`;
    const before = await send<ProCase>('GET', path);
    expect(before.can_work).toBe(true);
    const note = { body: 'E2E internal note', internal: true, wait: false, client_uuid: `e2e-${Date.now()}` };
    const after = await send<ProCase>('POST', `${path}/messages`, note);
    expect(after.messages.at(-1)).toMatchObject({ body: note.body, internal: true });
    const again = await send<ProCase>('POST', `${path}/messages`, note); // a retry does not post twice
    expect(again.messages).toHaveLength(after.messages.length);
  }, 60000);

  test('a call: allow, ring, link for the browser, hang up', async () => {
    const { items } = await send<{ items: ProRow[] }>('GET', '/pro/queue?queue=mine');
    const allowed = await send<ProCase>('POST', `/pro/cases/${items[0].id}/calls`, { enabled: true });
    expect(allowed).toMatchObject({ own: true, calls_enabled: true, can_call: true });
    const call = await send<Call>('POST', '/calls', { kind: 'video', case_id: items[0].id });
    expect(call).toMatchObject({ state: 'ringing', mine: true, pro: true });
    expect(await send('GET', '/calls/current')).toMatchObject({ call: { id: call.id }, expecting: true });
    const { url: address } = await send<{ url: string }>('POST', `/calls/${call.id}/link`, {});
    expect(address).toContain(`/app/call-link/${call.id}/`);
    expect((await send<Call>('POST', `/calls/${call.id}/end`, {})).state).toBe('missed');
    await send('POST', `/pro/cases/${items[0].id}/calls`, { enabled: false });
  }, 60000);
});

const { KACH_VET_E2E_DISTRIBUTOR_EMAIL: distributor } = process.env;

(url && distributor && password ? describe : describe.skip)('Distributor orders against a running server', () => {
  beforeAll(async () => {
    useSession.getState().setServer(url!);
    const result = await send<SignedIn>('POST', '/auth/login', { email: distributor, password, device: { name: 'e2e', platform: 'android' } });
    expect(result.user.distributor).toBe(true);
    await useSession.getState().signIn(result.access_token, result.user);
  }, 30000);

  afterAll(async () => {
    await send('POST', '/auth/logout');
    useSession.getState().expire();
  });

  test('queues and an offered order without the customer', async () => {
    const lists = Object.fromEntries(await Promise.all(['new', 'active', 'done'].map(
      async (queue) => [queue, await send<DistributorOrders>('GET', `/distributor/orders?queue=${queue}`)] as const)));
    expect(lists.new.states.length).toBeGreaterThan(0);
    expect(lists.new.items.length).toBeGreaterThan(0); // the test distributor needs one offered order
    const order = await send<DistributorOrder>('GET', `/distributor/orders/${lists.new.items[0].id}`);
    expect(order).toMatchObject({ mine: false, contact: null, steps: [] });
    expect(order.lines.length).toBeGreaterThan(0);
  }, 60000);
});
