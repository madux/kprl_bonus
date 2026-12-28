/** The server's links (home banner, notifications, deep links) are web-app paths. */
export type Target = { name: string; params?: { id: number } };

const ROUTES: [RegExp, string][] = [
  [/^\/animals\/(\d+)$/, 'Animal'],
  [/^\/units\/(\d+)$/, 'Unit'],
  [/^\/farms\/(\d+)$/, 'Farm'],
  [/^\/reminders\/(\d+)$/, 'Reminder'],
  [/^\/vet\/cases\/(\d+)$/, 'Case'],
  [/^\/products\/(\d+)$/, 'Product'],
  [/^\/learn\/a\/(\d+)$/, 'Article'],
  [/^\/orders\/(\d+)$/, 'Order'],
  [/^\/orders$/, 'Orders'],
  [/^\/cart$/, 'Cart'],
  [/^\/appointments\/(\d+)$/, 'Appointment'],
  [/^\/appointments$/, 'Appointments'],
  [/^\/pro\/cases\/(\d+)$/, 'ProCase'],
  [/^\/pro$/, 'Pro'],
  [/^\/distributor\/orders\/(\d+)$/, 'DistributorOrder'],
  [/^\/distributor$/, 'DistributorOrders'],
  [/^\/assistant\/(\d+)$/, 'AssistantChat'],
  [/^\/assistant$/, 'Assistant'],
  [/^\/reminders$/, 'Reminders'],
  [/^\/account(\/.*)?$/, 'Account'],
  [/^\/notifications$/, 'Notifications'],
  [/^\/farms$/, 'Farms'],
];

export function target(path: string | null | undefined): Target | null {
  if (!path) return null;
  const clean = path.replace(/^\/app(?=\/)/, '').split('?')[0];
  for (const [pattern, name] of ROUTES) {
    const found = clean.match(pattern);
    if (found) return found[1] && !found[1].startsWith('/') ? { name, params: { id: Number(found[1]) } } : { name };
  }
  return null;
}
