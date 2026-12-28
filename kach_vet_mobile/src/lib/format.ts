const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const two = (n: number) => String(n).padStart(2, '0');

/** YYYY-MM-DD in the phone's own time. */
export const isoDay = (date: Date = new Date()) => `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;

export function day(iso?: string | null): string {
  if (!iso) return '';
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

export function dueLabel(iso: string, today = isoDay()): string {
  const days = Math.round((Date.parse(iso) - Date.parse(today)) / 86400000);
  if (days === 0) return 'Today';
  if (days === 1) return 'Tomorrow';
  if (days < 0) return days === -1 ? '1 day overdue' : `${-days} days overdue`;
  return day(iso);
}

export const count = (n: number) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

/** A server time shown in Nigeria time (UTC+1 all year), whatever the phone is set to. */
export function lagos(iso: string) {
  const at = new Date(Date.parse(iso) + 3600000);
  const key = at.toISOString().slice(0, 10);
  const time = at.toISOString().slice(11, 16);
  const weekday = WEEKDAYS[at.getUTCDay()];
  const date = `${at.getUTCDate()} ${MONTHS[at.getUTCMonth()]}`;
  return { key, time, weekday, date, full: `${weekday}, ${date} ${at.getUTCFullYear()}, ${time}` };
}

/** True when `current` is an older version than `required`. */
export function olderThan(current: string, required: string): boolean {
  const a = current.split('.').map(Number);
  const b = required.split('.').map(Number);
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const x = a[i] || 0;
    const y = b[i] || 0;
    if (x !== y) return x < y;
  }
  return false;
}

/** The assistant writes steps as "- step". */
export const bullets = (text: string) => text.replace(/^- /gm, '• ');

/** Article bodies are HTML from Odoo. Turn them into paragraphs of plain text. */
export function htmlToBlocks(html: string): { heading: boolean; text: string }[] {
  const marked = html
    .replace(/<(script|style)[\s\S]*?<\/\1>/gi, '')
    .replace(/<h[1-6][^>]*>/gi, '\n\u0001')
    .replace(/<li[^>]*>/gi, '\n• ')
    .replace(/<\/(p|h[1-6]|li|div|ul|ol|tr)>|<br\s*\/?>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/&amp;/g, '&');
  return marked
    .split('\n')
    .map((line) => ({ heading: line.startsWith('\u0001'), text: line.replace('\u0001', '').trim() }))
    .filter((block) => block.text);
}

/** Money arrives as whole kobo. */
export function naira(kobo: number): string {
  const [whole, part] = (Math.abs(kobo) / 100).toFixed(2).split('.');
  return `${kobo < 0 ? '-' : ''}₦${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${part === '00' ? '' : `.${part}`}`;
}

/** "25 min", "3 h 10 min", "2 days"; the sign is ignored. */
export function span(ms: number): string {
  const minutes = Math.round(Math.abs(ms) / 60000);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  return `${Math.floor(hours / 24)} days`;
}
