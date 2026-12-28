/** Shapes returned by /api/v1, written from the controllers in kach_vet/controllers. */
export type Id = number;
export type Named = { id: Id; name: string };
export type Page<T> = { items: T[]; next_cursor: string | null; has_more: boolean };

export type User = {
  id: Id;
  name: string;
  first_name: string;
  email: string | null;
  email_verified: boolean;
  phone: string | null;
  has_farm: boolean;
  keeps_pets: boolean;
  needs_consent: boolean;
  /** Works on Ask a Vet cases: shows Pro mode. */
  pro?: boolean;
  distributor?: boolean;
  /** May use the AI assistant. */
  assistant?: boolean;
};
export type SignedIn = { user: User; access_token: string; deletion_cancelled?: boolean; ok?: boolean; message?: string };

export type Species = Named & { code: string; kind: string };
export type Config = {
  min_app_version: string;
  support_phone: string | null;
  terms_url: string | null;
  privacy_url: string | null;
  disclaimer: string;
  sales_phone: string | null;
  vet_hours: string;
  species: Species[];
  assistant?: boolean;
};

export type FileRef = { id: Id; name: string; mimetype: string; size: number; url: string };

export type Animal = {
  id: Id | string;
  name: string;
  tag_no: string | null;
  species_id: Id;
  species_name?: string;
  species_code?: string;
  breed_id: Id | null;
  breed_name?: string | null;
  sex: string;
  age_label?: string | null;
  weight?: number | null;
  status?: string;
  photo_url?: string | null;
  next_due?: { name: string; date: string; overdue: boolean } | null;
  waiting?: boolean;
  birth_date?: string | null;
  colour_markings?: string | null;
  notes?: string | null;
  care_notes?: string | null;
  allergy_list?: { id: Id; substance: string }[];
  withdrawal_end_date?: string | null;
  check_label?: boolean;
  guidelines?: string[];
};

export type HealthEvent = {
  id: Id | string;
  type: string;
  type_label: string;
  date: string;
  summary?: string;
  product_name: string | null;
  dose?: string | null;
  notes?: string | null;
  next_due_date?: string | null;
  withdrawal_end_date?: string | null;
  editable: boolean;
  waiting?: boolean;
  files: FileRef[];
};

export type Unit = {
  id: Id;
  farm_id: Id;
  farm_name: string;
  name: string;
  species_id: Id;
  species_name: string;
  species_kind: string;
  purpose: string | null;
  age_days: number | null;
  alive: number;
  mortality_rate: number;
  status: string;
  logged_today: boolean;
  role: string;
  deaths_today?: number;
  can_log?: boolean;
};

export type Farm = {
  id: Id;
  name: string;
  farm_type: string | null;
  town: string | null;
  lga: string | null;
  state_id: Id | null;
  state_name: string | null;
  role: string;
  active_units: number;
  alive: number;
  units?: Unit[];
  tasks_due?: number;
  mortality_week?: number | null;
};

export type Day = {
  id: Id | string;
  date: string;
  mortality: number;
  culls: number;
  sold: number;
  added: number;
  feed_kg: number;
  water_litres: number;
  eggs_collected: number;
  eggs_cracked: number;
  avg_weight_g: number;
  notes: string | null;
  waiting?: boolean;
};

export type Stats = {
  alive: number;
  mortality_rate: number;
  mortality_week: number;
  feed_kg: number | null;
  avg_weight_g: number | null;
  fcr: number | null;
  laying_week: number | null;
};

export type Reminder = {
  id: Id;
  name: string;
  type: string;
  date: string;
  time: string;
  state: string;
  overdue: boolean;
  subject: string | null;
  animal_id: Id | null;
  unit_id: Id | null;
  repeat: string;
  can_save_history: boolean;
  note?: string | null;
  updated?: string;
  remind_at_time?: boolean;
  remind_1d?: boolean;
  repeat_every?: number | null;
};
export type ReminderPage = Page<Reminder> & { overdue_count: number; today: string };
export type Subjects = { animals: (Named & { species_id: Id })[]; units: (Named & { species_id: Id })[] };

export type Alert = { id: Id; title: string; body: string; date: string; read: boolean; link: string | null };

export type ProductCard = {
  id: Id;
  name: string;
  category_label?: string;
  price_kobo?: number | null;
  image_url: string | null;
  species: string[];
  used_for: string | null;
};
export type Product = ProductCard & {
  withdrawn?: boolean;
  shop?: ShopOffer | null;
  indications?: string;
  dosage?: string;
  doses?: { species: string; dose: string; route: string | null; duration: string | null }[];
  precautions?: string;
  leaflet?: { url: string } | null;
  saved: boolean;
  articles: Named[];
};

export type ArticleCard = {
  id: Id;
  name: string;
  type_label?: string;
  summary: string | null;
  reading_minutes: number;
  image_url: string | null;
  reason?: string | null;
};
export type Article = ArticleCard & {
  body: string;
  saved: boolean;
  products: ProductCard[];
  video: { url: string; size_mb: number | null } | null;
};

export type CaseCard = {
  id: Id;
  reference: string | null;
  subject: string | null;
  about: { name: string } | null;
  state: string;
  state_label: string;
  preview: string | null;
  time: string;
  unread: boolean;
};
export type Message = {
  id: Id; author: string; name: string | null; body: string; date: string; files: FileRef[];
  product: { id: Id; name: string; category_label: string | null } | null;
};
export type Case = CaseCard & {
  description: string | null;
  category: string | null;
  messages: Message[];
  files: FileRef[];
  outcome: { summary: string; category: string | null } | null;
  rating: number | null;
  can_reopen: boolean;
  can_call: boolean;
};
export type Call = {
  id: Id; kind: 'voice' | 'video'; kind_label: string; state: 'ringing' | 'active' | 'ended' | 'missed' | 'declined';
  pro: boolean; mine: boolean; name: string; title: string | null; case_id: Id | null; appointment_id: Id | null; seconds: number;
};
export type AiSource = { kind: string; title: string; label: string; section: string; record_id: Id | null; path: string | null; quote: string };
export type AiMessage = {
  id: Id; author: 'customer' | 'assistant'; body: string; date: string; emergency: boolean;
  outcome: string | null; sources: AiSource[]; feedback: 'up' | 'down' | null;
};
export type AiChat = {
  id: Id; title: string; date: string; emergency: boolean; waiting: boolean; about: string | null; left: number; messages: AiMessage[];
};
export type AiChats = { items: { id: Id; title: string; date: string }[]; next_cursor: string | null; left: number };

export type CaseOptions = {
  subjects: { kind: string; id: Id; name: string; species: string | null }[];
  categories: { id: string; label: string }[];
  urgencies: { id: string; label: string }[];
  open_now: boolean;
  suspended: boolean;
};

export type Home = {
  banner: { kind: string; text: string; path: string } | null;
  due: { items: Reminder[]; total: number };
  units: Unit[];
  pets: Animal[];
  cases: CaseCard[];
  learn: { species: string | null; personal: boolean; items: ArticleCard[] };
  spotlight: ProductCard | null;
};

export type Profile = {
  first_name: string;
  last_name: string;
  email: string | null;
  email_verified: boolean;
  phone: string | null;
  state_id: Id | null;
  lga: string | null;
  photo_url: string | null;
};
export type Preferences = {
  notifications: Record<string, Record<string, boolean>>;
  extras: { missing_record: boolean; season_advice: boolean };
  quiet: { on: boolean; start: string; end: string };
  consents: { marketing: boolean; analytics: boolean };
};
export type Device = { id: Id; name: string; platform: string; current: boolean; last_seen: string };
export type Member = { id: Id | null; name: string | null; phone: string; role: string; state: string; sms_failed?: boolean };
export type Programme = Named & { lines: { id: Id; day_of_age: number; name: string }[] };
export type Distributors = { state_id: Id | null; states: Named[]; items: { id: Id; name: string; phone: string | null; address: string | null }[] };
export type Deleted = { kind: 'animal' | 'farm'; id: Id; name: string; until: string };

export type ShopOffer = {
  currency: string;
  variants: { id: Id; label: string | null; price_kobo: number; stock: 'in' | 'low' | 'out'; problem: string | null }[];
};

export type CartLine = {
  id: Id; variant_id: Id; product_id: Id; name: string; pack: string | null; quantity: number; image_url: string | null;
  unit_price_kobo: number; total_kobo: number; changed_from_kobo: number | null; problem: string | null;
};

export type Cart = {
  lines: CartLine[]; count: number; items_kobo: number; tax_kobo: number; total_kobo: number;
  delivery_kobo: number | null; delivery_estimate_kobo: number | null; delivery_time: string | null; currency: string;
};

export type CheckoutOptions = {
  addresses: { id: Id; street: string; landmark: string | null; lga: string | null; state: string | null; phone: string | null; fee_kobo: number | null }[];
  states: { id: Id; name: string; fee_kobo: number | null }[];
  state_id: Id | null;
  pickups: { id: Id; name: string; address: string | null; hours: string | null; phone: string | null }[];
  can_pay_online: boolean; can_pay_on_delivery: boolean; delivery_time: string | null;
};

export type OrderCard = {
  id: Id; name: string; placed_on: string; status: string; status_label: string; total_kobo: number; summary: string;
};

export type Order = OrderCard & Cart & {
  fulfilment: 'delivery' | 'pickup'; payment: 'paystack' | 'cod'; to: string;
  timeline: { id: string; label: string; at: string | null; done: boolean }[];
  invoice_url: string | null; can_pay: boolean; can_cancel: boolean;
  handled_by: { name: string; phone: string | null } | null;
};

export type StockSource = 'own' | 'kprl';
export type DistributorStep = 'packed' | 'dispatched' | 'delivered' | 'release';

export type DistributorOrderCard = OrderCard & {
  fulfilment: 'delivery' | 'pickup'; payment: 'paystack' | 'cod'; area: string | null; until: string | null; mine: boolean;
  source: StockSource | null; source_label: string | null; settled: boolean | null;
};

export type DistributorOrders = {
  items: DistributorOrderCard[]; counts: { new: number; active: number }; to_settle_kobo: number; states: string[];
};

export type DistributorOrder = DistributorOrderCard & {
  lines: { id: Id; name: string; pack: string | null; quantity: number; total_kobo: number }[]; delivery_kobo: number | null;
  contact: { name: string; phone: string | null; address: string | null } | null; steps: DistributorStep[];
};

export type Appointment = {
  id: Id; type: 'phone' | 'video' | 'visit'; type_label: string; start: string; end: string; status: string; status_label: string;
  vet: string; farm: string | null; note: string | null; case_id: Id | null; fee_kobo: number; paid: boolean; hold_until: string | null;
  can_pay: boolean; can_cancel: boolean; can_join: boolean; refund_due: boolean; invoice_url: string | null;
};

export type AppointmentOptions = {
  types: { id: 'phone' | 'video' | 'visit'; label: string; fee_kobo: number }[];
  farms: { id: Id; name: string; state: string | null }[];
  farm_id: Id | null;
  slots: { id: Id; start: string; end: string; vet: string; types: string[] }[];
  case_vet: string | null; can_pay: boolean; phone: string | null;
};

export type ProQueue = 'new' | 'mine' | 'awaiting' | 'appointments' | 'resolved' | 'all';
export type ProSummary = {
  kpis: { open: number; unassigned: number; breaching: number; mine: number; first_reply_minutes: number | null; rating: number | null; rated: number };
  counts: Partial<Record<ProQueue, number>>;
  is_manager: boolean;
  can_claim: boolean;
};
export type ProRow = {
  id: Id; reference: string; customer: string; subject: string | null; about: string | null; species: string | null; category: string | null;
  state: string; state_label: string; urgency: string; urgency_label: string; submitted_on: string | null;
  sla: 'ok' | 'warning' | 'breached' | 'met' | null; due: string | null; assignee: string | null; mine: boolean; flagged: boolean; unread: boolean;
};
export type ProAppointment = { id: Id; start: string; customer: string; type_label: string; farm: string | null; note: string | null; case_id: Id | null; can_join: boolean };
export type ProOptions = { outcomes: { id: string; label: string }[]; outcome_length: number };
type ProHistory = {
  shared: true; about: { line: string | null }; allergies: string | null; facts: { label: string; value: string }[];
  days: { id: Id; date: string; mortality: number }[];
  events: { id: Id; date: string; type_label: string; product_name: string | null; condition: string | null }[];
  previous: { id: Id; reference: string; state_label: string; outcome: string | null }[];
};
export type ProCase = ProRow & {
  description: string | null; symptoms: string[]; affected_count: number | null; dead_count: number | null; files: FileRef[];
  customer_card: { name: string; location: string | null; account_type: string | null; phone: string | null };
  history: ProHistory | { shared: false; about: { line: string | null } } | null;
  messages: (Message & { internal: boolean; recommendation: { id: Id; product: string | null; description: string; dose: string | null; duration: string | null }[] })[];
  outcome: { summary: string; category: string | null } | null;
  assistant_chat: { id: Id; from: 'customer' | 'assistant'; text: string }[];
  flag: { disease: string } | null; can_claim: boolean; can_work: boolean;
  own: boolean; open: boolean; calls_enabled: boolean; can_call: boolean;
};
