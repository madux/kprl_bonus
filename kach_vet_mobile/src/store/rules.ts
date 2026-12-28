/** The offline rules, the same as the web app's core/outbox.js. Pure, so they can be tested. */
export type Body = Record<string, unknown>;

export type Queued = {
  id: string;
  method: 'POST' | 'PATCH';
  path: string;
  body: Body;
  base?: Body | null;
  key: string;
  status: 'waiting' | 'clash' | 'confirm' | 'rejected';
  message?: string;
};

export const CACHED = /^\/(home|animals|farms|units|reminders|consultations|species|states|config|programmes)(\/|\?|$)/;

type Rule = { method: 'POST' | 'PATCH'; path: RegExp; label: (b: Body) => string; check?: (path: string, b: Body) => string };

/** The writes that may wait: each is safe to send twice (idempotency key, client_uuid or one row per day). */
export const QUEUEABLE: Rule[] = [
  { method: 'POST', path: /^\/animals$/, label: (b) => `New animal: ${b.name}` },
  { method: 'PATCH', path: /^\/animals\/\d+$/, label: (b) => `Changes to ${b.name}`, check: (path) => path },
  { method: 'POST', path: /^\/animals\/\d+\/events$/, label: (b) => `Health record, ${b.date}` },
  { method: 'POST', path: /^\/units\/\d+\/events$/, label: (b) => `Flock health record, ${b.date}` },
  { method: 'POST', path: /^\/units\/\d+\/records$/, label: (b) => `Daily record, ${b.date}`, check: (path, b) => `${path}?date=${b.date}` },
  { method: 'POST', path: /^\/reminders$/, label: (b) => `New reminder: ${b.name || b.date || ''}` },
  { method: 'POST', path: /^\/reminders\/\d+\/(done|skip|snooze)$/, label: () => 'Reminder update' },
];

export const ruleFor = (method: string, path: string) => QUEUEABLE.find((r) => r.method === method && r.path.test(path));

const plain = (v: unknown) =>
  v === null || v === undefined || v === '' || v === 0 || v === false ? '' : String(Number.isNaN(Number(v)) ? v : Number(v));

/** Fields somebody else changed on the server since this change was made, and that differ from ours. */
export function clashes(item: Pick<Queued, 'body' | 'base'>, current: Body | null | undefined): string[] {
  if (!current) return [];
  return Object.keys(item.body).filter(
    (key) =>
      !['date', 'client_uuid', 'confirm'].includes(key) &&
      key in current &&
      plain(current[key]) !== plain(item.body[key]) &&
      !(item.base && plain(current[key]) === plain(item.base[key])),
  );
}

type List = { items: Body[] } & Body;

/** Show what is waiting to be sent on top of what the server said. */
export function overlay<T>(path: string, data: T, queue: Queued[]): T {
  const items = queue.filter((i) => i.status === 'waiting');
  if (!items.length) return data;
  const [route, query = ''] = path.split('?');
  const bodies = (p: string) => items.filter((i) => i.method === 'POST' && i.path === p);
  const row = (i: Queued, extra: Body = {}): Body => ({ ...i.body, ...extra, id: `local-${i.id}`, waiting: true });
  const list = data as unknown as List;
  if (route === '/animals' && !query.includes('archived') && !query.includes('cursor')) {
    return { ...list, items: [...bodies(route).map((i) => row(i)), ...list.items] } as unknown as T;
  }
  if (/^\/(animals|units)\/\d+\/events$/.test(route) && !query) {
    const added = bodies(route).map((i) =>
      row(i, { type_label: 'Health record', product_name: i.body.product || null, symptoms: [], files: [], editable: false }),
    );
    return { ...list, items: [...added, ...list.items] } as unknown as T;
  }
  if (/^\/units\/\d+\/records$/.test(route)) {
    const queued = bodies(route);
    if (query.startsWith('date=')) {
      const day = queued.find((i) => i.body.date === query.slice(5, 15));
      return day ? ({ ...(data as object), ...day.body, waiting: true } as unknown as T) : data;
    }
    if (!query) {
      const days = new Set(queued.map((i) => i.body.date));
      return { ...list, items: [...queued.map((i) => row(i)), ...list.items.filter((d) => !days.has(d.date))] } as unknown as T;
    }
  }
  return data;
}
