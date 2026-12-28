import { useMemo, useState } from 'react';
import { Alert } from 'react-native';

import { send } from '../api/client';
import type { Alert as Notice, Id, Reminder, ReminderPage, Subjects } from '../api/types';
import { ask, Field, Form, Values } from '../components/Form';
import { Button, Card, CheckDraw, Chips, Empty, Loaded, Row, Screen, T } from '../components/ui';
import { scheduleReminders } from '../features/notifications';
import { refreshAll, useApi, usePaged } from '../features/queries';
import { day, dueLabel, isoDay } from '../lib/format';
import { write } from '../store/outbox';
import { change, ReminderRow, useNav, useParams } from './shared';

export function RemindersScreen() {
  const nav = useNav();
  const [tab, setTab] = useState<'upcoming' | 'overdue' | 'done'>('upcoming');
  const query = useApi<ReminderPage>(`/reminders?tab=${tab}&limit=100`);
  return (
    <Screen onRefresh={() => query.refetch()} refreshing={query.isRefetching}>
      <Button title="New reminder" icon="plus" onPress={() => nav.go('ReminderForm')} />
      <Chips value={tab} onChange={setTab} options={[
        { id: 'upcoming', label: 'Upcoming' },
        { id: 'overdue', label: `Overdue${query.data?.overdue_count ? ` (${query.data.overdue_count})` : ''}` },
        { id: 'done', label: 'Done' },
      ]} />
      <Loaded query={query}>
        {(page) => page.items.length ? <Card>{page.items.map((r) => <ReminderRow key={r.id} reminder={r} />)}</Card> : <Empty text="Nothing here." />}
      </Loaded>
    </Screen>
  );
}

const SNOOZES: [string, string][] = [['1h', '1 hour'], ['tomorrow', 'Tomorrow, 07:00'], ['3days', 'In 3 days']];

export function ReminderScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const query = useApi<Reminder>(`/reminders/${id}`);
  const [done, setDone] = useState(false);

  const act = async (path: string, body: Record<string, unknown>) => {
    try {
      await change('POST', `/reminders/${id}/${path}`, body);
      scheduleReminders();
      return true;
    } catch (error) {
      Alert.alert('Not saved', (error as Error).message);
      return false;
    }
  };

  if (done) {
    return (
      <Screen>
        <Card style={{ alignItems: 'center' }}>
          <CheckDraw />
          <T v="h2">Done</T>
        </Card>
        <Button title="Back" onPress={() => nav.back()} />
      </Screen>
    );
  }

  return (
    <Screen>
      <Loaded query={query}>
        {(r) => {
          const open = !['done', 'skipped', 'cancelled'].includes(r.state);
          return (
            <>
              <T v="h1">{r.name}</T>
              <T muted>{[r.subject, day(r.date), r.time, dueLabel(r.date)].filter(Boolean).join(' · ')}</T>
              {!!r.note && <Card><T>{r.note}</T></Card>}
              {open && (
                <>
                  <Button title="Mark done" icon="check" onPress={async () => {
                    if (await act('done', { save_history: r.can_save_history })) setDone(true);
                  }} />
                  <Button kind="secondary" title="Edit" onPress={() => nav.go('ReminderForm', { reminder: r })} />
                  <T v="label">Remind me later</T>
                  {SNOOZES.map(([option, label]) => (
                    <Button key={option} kind="secondary" title={label} onPress={async () => { if (await act('snooze', { option })) nav.back(); }} />
                  ))}
                  <Button kind="text" title="Skip this one" onPress={async () => { if (await act('skip', {})) nav.back(); }} />
                  <Button kind="danger" title="Delete reminder" onPress={async () => {
                    if (!(await ask('Delete this reminder?'))) return;
                    try {
                      await send('DELETE', `/reminders/${id}`);
                      refreshAll();
                      scheduleReminders();
                      nav.back();
                    } catch (error) {
                      Alert.alert('Not deleted', (error as Error).message);
                    }
                  }} />
                </>
              )}
            </>
          );
        }}
      </Loaded>
    </Screen>
  );
}

const TYPES = [
  ['vaccination', 'Vaccination'], ['deworming', 'Deworming'], ['medication', 'Medication'], ['follow_up', 'Follow-up'],
  ['appointment', 'Appointment'], ['weighing', 'Weighing'], ['care', 'Care activity'], ['other', 'Custom'],
].map(([id, label]) => ({ id, label }));
const REPEATS = [['none', 'Never'], ['daily', 'Daily'], ['weekly', 'Weekly'], ['monthly', 'Monthly'], ['every_n', 'Every N days']].map(([id, label]) => ({ id, label }));

export function ReminderFormScreen() {
  const nav = useNav();
  const { reminder } = useParams<{ reminder?: Reminder }>();
  const subjects = useApi<Subjects>('/reminders/subjects');
  const fields = useMemo<Field[]>(() => [
    { name: 'type', label: 'Type', type: 'choice', required: true, options: TYPES },
    { name: 'name', label: 'Title', required: true },
    {
      name: 'subject', label: 'For', type: 'choice',
      options: [
        ...(subjects.data?.animals ?? []).map((a) => ({ id: `animal:${a.id}`, label: a.name })),
        ...(subjects.data?.units ?? []).map((u) => ({ id: `unit:${u.id}`, label: u.name })),
      ],
    },
    { name: 'date', label: 'Date', type: 'date', required: true },
    { name: 'time', label: 'Time', type: 'time', required: true },
    { name: 'repeat', label: 'Repeat', type: 'choice', required: true, options: REPEATS },
    { name: 'repeat_every', label: 'Every how many days', type: 'number', when: (v: Values) => v.repeat === 'every_n' },
    { name: 'remind_at_time', label: 'Remind me at the time', type: 'switch' },
    { name: 'remind_1d', label: 'Remind me 1 day before', type: 'switch' },
    { name: 'note', label: 'Note', type: 'multiline' },
  ], [subjects.data]);
  return (
    <Screen>
      <Form fields={fields}
        initial={reminder
          ? { ...reminder, subject: reminder.animal_id ? `animal:${reminder.animal_id}` : reminder.unit_id ? `unit:${reminder.unit_id}` : '' }
          : { type: 'vaccination', date: isoDay(), time: '07:00', repeat: 'none', remind_at_time: true, remind_1d: true }}
        submit="Save reminder"
        onSubmit={async ({ subject, ...values }) => {
          const [kind, id] = String(subject || '').split(':');
          const body = { ...values, ...(id ? { [`${kind}_id`]: Number(id) } : {}) };
          // `updated` lets the server refuse an edit of something changed elsewhere since it was opened
          // what the form doesn't show (SMS, other offsets, repeat end) is sent back unchanged
          if (reminder) await send('PATCH', `/reminders/${reminder.id}`, { ...reminder, animal_id: null, unit_id: null, ...body });
          else await write('POST', '/reminders', body);
          refreshAll();
          scheduleReminders();
          nav.back();
        }} />
    </Screen>
  );
}

export function NotificationsScreen() {
  const nav = useNav();
  const list = usePaged<Notice>('/notifications');
  return (
    <Screen onRefresh={() => list.refetch()} refreshing={list.isRefetching}>
      {list.items.some((n) => !n.read) && (
        <Button kind="secondary" title="Mark all read" onPress={async () => {
          try {
            await send('POST', '/notifications/read', { all: true });
            refreshAll();
          } catch (error) {
            Alert.alert('Not saved', (error as Error).message);
          }
        }} />
      )}
      <Loaded query={list}>
        {() => list.items.length ? (
          <>
            {list.items.map((n) => (
              <Card key={n.id} tone={n.read ? undefined : 'info'}>
                <Row title={n.title} sub={n.body} icon="bell" onPress={() => {
                  send('POST', '/notifications/read', { ids: [n.id] }).then(refreshAll, () => undefined);
                  nav.open(n.link);
                }} />
              </Card>
            ))}
            {list.hasNextPage && <Button kind="text" title="Show more" onPress={list.more} />}
          </>
        ) : <Empty text="No notifications." />}
      </Loaded>
    </Screen>
  );
}
