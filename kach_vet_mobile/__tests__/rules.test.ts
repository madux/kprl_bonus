import { bullets, day, dueLabel, htmlToBlocks, lagos, naira, olderThan, span } from '../src/lib/format';
import { target } from '../src/navigation/paths';
import { CACHED, clashes, overlay, Queued, ruleFor } from '../src/store/rules';

const item = (over: Partial<Queued>): Queued => ({ id: '1', key: 'k', method: 'POST', path: '/animals', body: {}, status: 'waiting', ...over });

test('only routine writes may wait', () => {
  expect(ruleFor('POST', '/animals')).toBeTruthy();
  expect(ruleFor('POST', '/units/4/records')).toBeTruthy();
  expect(ruleFor('POST', '/reminders/9/done')).toBeTruthy();
  expect(ruleFor('POST', '/consultations/1/submit')).toBeUndefined();
  expect(ruleFor('POST', '/auth/login')).toBeUndefined();
});

test('a clash is a field changed on both sides to different values', () => {
  const change = { body: { date: '2026-12-24', mortality: 2, feed_kg: 10 }, base: { mortality: 0, feed_kg: 0 } };
  expect(clashes(change, { mortality: 5, feed_kg: 0 })).toEqual(['mortality']);
  expect(clashes(change, { mortality: 2, feed_kg: 10 })).toEqual([]);
  expect(clashes(change, null)).toEqual([]);
});

test('waiting rows show on top of the saved list', () => {
  const list = { items: [{ id: 3, name: 'Saved' }] };
  const shown = overlay('/animals', list, [item({ body: { name: 'New' } })]);
  expect(shown.items.map((i: any) => i.name)).toEqual(['New', 'Saved']);
  expect(overlay('/animals', list, [item({ status: 'rejected' })])).toBe(list);
});

test('a waiting daily record replaces that day', () => {
  const queued = item({ path: '/units/4/records', body: { date: '2026-12-24', mortality: 1 } });
  const shown = overlay('/units/4/records', { items: [{ id: 1, date: '2026-12-24', mortality: 0 }] }, [queued]);
  expect(shown.items).toHaveLength(1);
  expect(overlay('/units/4/records?date=2026-12-24', null, [queued])).toMatchObject({ mortality: 1, waiting: true });
});

test('server links open app screens', () => {
  expect(target('/app/animals/7')).toEqual({ name: 'Animal', params: { id: 7 } });
  expect(target('/vet/cases/2')).toEqual({ name: 'Case', params: { id: 2 } });
  expect(target('/account/devices')).toEqual({ name: 'Account' });
  expect(target('/pro/cases/5')).toEqual({ name: 'ProCase', params: { id: 5 } });
  expect(target('/pro?queue=appointments')).toEqual({ name: 'Pro' });
  expect(target('/app/distributor/orders/9')).toEqual({ name: 'DistributorOrder', params: { id: 9 } });
  expect(target('/distributor')).toEqual({ name: 'DistributorOrders' });
  expect(target('/unknown')).toBeNull();
});

test('dates, versions and article text', () => {
  expect(day('2026-12-24')).toBe('24 Dec 2026');
  expect(dueLabel('2026-12-23', '2026-12-24')).toBe('1 day overdue');
  expect(olderThan('1.0.0', '1.0.1')).toBe(true);
  expect(olderThan('1.2.0', '1.1.9')).toBe(false);
  expect(htmlToBlocks('<h2>Signs</h2><ul><li>Cough &amp; fever</li></ul><script>x()</script>')).toEqual([
    { heading: true, text: 'Signs' },
    { heading: false, text: '• Cough & fever' },
  ]);
});

test('money is shown from kobo, and server links open shop screens', () => {
  expect([naira(1250000), naira(161250), naira(0)]).toEqual(['₦12,500', '₦1,612.50', '₦0']);
  expect(target('/app/orders/40')).toEqual({ name: 'Order', params: { id: 40 } });
  expect(target('/learn/a/7')).toEqual({ name: 'Article', params: { id: 7 } });
});

test('appointment times are shown in Nigeria time', () => {
  expect(lagos('2026-12-31T23:30:00Z')).toMatchObject({ key: '2027-01-01', time: '00:30', full: 'Fri, 1 Jan 2027, 00:30' });
  expect(target('/appointments/3')).toEqual({ name: 'Appointment', params: { id: 3 } });
});

test('waiting times read naturally', () => {
  expect(span(25 * 60000)).toBe('25 min');
  expect(span(-190 * 60000)).toBe('3 h 10 min');
  expect(span(50 * 3600000)).toBe('2 days');
});

test('assistant links open, and its chats are neither kept nor queued', () => {
  expect(target('/assistant/4')).toEqual({ name: 'AssistantChat', params: { id: 4 } });
  expect(target('/assistant?product=3')).toEqual({ name: 'Assistant' });
  expect(CACHED.test('/assistant/chats/4')).toBe(false);
  expect(ruleFor('POST', '/assistant/chats')).toBeUndefined();
  expect(bullets('Do this:\n- one\n- two-three')).toBe('Do this:\n• one\n• two-three');
});

test("a professional's screens are never kept on the phone", () => {
  expect(CACHED.test('/pro/cases/5')).toBe(false);
  expect(ruleFor('POST', '/pro/cases/5/messages')).toBeUndefined();
});
