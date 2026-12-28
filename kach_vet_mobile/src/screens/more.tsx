/** The less frequent jobs: team, invites, programmes, closing a flock, an animal leaving, distributors. */
import { useState } from 'react';
import { Alert, Linking } from 'react-native';

import { send } from '../api/client';
import type { Distributors, Id, Member, Programme, Unit } from '../api/types';
import { ask, Field, Form } from '../components/Form';
import { Button, Card, Chips, Empty, Heading, Loaded, Row, Screen, T } from '../components/ui';
import { scheduleReminders } from '../features/notifications';
import { refreshAll, useApi } from '../features/queries';
import { isoDay } from '../lib/format';
import { change, useNav, useParams } from './shared';

const failed = (error: unknown) => Alert.alert('Not saved', (error as Error).message);
const ROLES = [{ id: 'manager', label: 'Manager' }, { id: 'worker', label: 'Worker' }, { id: 'viewer', label: 'Viewer' }];

export function TeamScreen() {
  const { farmId, manage } = useParams<{ farmId: Id; manage: boolean }>();
  const query = useApi<Member[]>(`/farms/${farmId}/members`);
  const [round, setRound] = useState(0);
  return (
    <Screen onRefresh={() => query.refetch()} refreshing={query.isRefetching}>
      <Loaded query={query}>
        {(members) => (
          <Card>
            {members.map((m) => (
              <Row key={m.id ?? 'owner'} title={m.name ?? m.phone} icon="user" sub={`${m.role}${m.state === 'invited' ? ' · invited' : ''}`}
                right={manage && m.id ? (
                  <Button kind="text" title="Remove" onPress={async () => {
                    if (!(await ask('Remove this person from the farm?'))) return;
                    await send('DELETE', `/members/${m.id}`).then(refreshAll, failed);
                  }} />
                ) : undefined} />
            ))}
          </Card>
        )}
      </Loaded>
      {manage && (
        <>
          <Heading>Invite someone</Heading>
          <Form key={round} submit="Send invite" initial={{ role: 'worker' }}
            fields={[{ name: 'phone', label: 'Phone number', type: 'phone', required: true }, { name: 'role', label: 'Role', type: 'choice', required: true, options: ROLES }]}
            onSubmit={async (values) => {
              const rows = await send<Member[]>('POST', `/farms/${farmId}/members`, values);
              if (rows.some((r) => r.sms_failed)) Alert.alert('Invite saved', 'The text message could not be sent.');
              setRound((n) => n + 1);
              refreshAll();
            }} />
        </>
      )}
    </Screen>
  );
}

/** Opened from the invite link: kachcare://farm-invites/<token> */
export function InviteScreen() {
  const nav = useNav();
  const { token } = useParams<{ token: string }>();
  const [busy, setBusy] = useState(false);
  return (
    <Screen>
      <T v="h2">Join a farm</T>
      <T muted>You have been invited to help look after a farm on KachCare.</T>
      <Button title="Accept invite" busy={busy} onPress={async () => {
        setBusy(true);
        try {
          await send('POST', `/farm-invites/${encodeURIComponent(token)}/accept`);
          refreshAll();
          nav.replace('Farms');
        } catch (error) {
          Alert.alert('Invite not accepted', (error as Error).message);
          setBusy(false);
        }
      }} />
    </Screen>
  );
}

export function ProgrammeScreen() {
  const nav = useNav();
  const { unit } = useParams<{ unit: Unit }>();
  const query = useApi<Programme[]>(`/programmes?species=${unit.species_id}&purpose=${unit.purpose ?? ''}`);
  const [done, setDone] = useState<Id[]>([]);
  return (
    <Screen>
      <Loaded query={query}>
        {(programmes) => programmes.length ? (
          <>
            <T muted>Tap the steps already given. Reminders are set for the rest.</T>
            {programmes.map((p) => (
              <Card key={p.id}>
                <T v="h3">{p.name}</T>
                {p.lines.map((line) => (
                  <Row key={line.id} title={line.name} sub={`Day ${line.day_of_age}`} icon={done.includes(line.id) ? 'check' : 'clock'}
                    onPress={() => setDone((ids) => (ids.includes(line.id) ? ids.filter((i) => i !== line.id) : [...ids, line.id]))} />
                ))}
                <Button title="Use this programme" onPress={async () => {
                  try {
                    const result = await send<{ reminders: number }>('POST', `/units/${unit.id}/apply-programme`, {
                      programme_id: p.id, done_line_ids: done.filter((id) => p.lines.some((l) => l.id === id)),
                    });
                    Alert.alert('Programme added', `${result.reminders} reminders set.`);
                    refreshAll();
                    scheduleReminders();
                    nav.back();
                  } catch (error) {
                    failed(error);
                  }
                }} />
              </Card>
            ))}
          </>
        ) : <Empty text="No approved programme for this species yet." />}
      </Loaded>
    </Screen>
  );
}

const CLOSE = [{ id: 'sold', label: 'Sold' }, { id: 'disease', label: 'Disease' }, { id: 'moved', label: 'Moved' }, { id: 'other', label: 'Other' }];

export function CloseUnitScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  return (
    <Screen>
      <Form submit="Close flock" fields={[{ name: 'reason', label: 'Why are you closing it', type: 'choice', required: true, options: CLOSE }]}
        onSubmit={async ({ confirm, reason }) => {
          await send('POST', `/units/${id}/close`, { reason, confirm });
          refreshAll();
          scheduleReminders();
          nav.back();
        }} />
    </Screen>
  );
}

const STATUSES = [{ id: 'sold', label: 'Sold' }, { id: 'transferred', label: 'Given away' }, { id: 'deceased', label: 'Died' }, { id: 'active', label: 'Still with me' }];

export function AnimalStatusScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const fields: Field[] = [
    { name: 'status', label: 'What happened', type: 'choice', required: true, options: STATUSES },
    { name: 'date', label: 'Date', type: 'date', when: (v) => v.status !== 'active' },
    { name: 'note', label: 'Note', type: 'multiline' },
  ];
  return (
    <Screen>
      <Form fields={fields} initial={{ date: isoDay() }} submit="Save" onSubmit={async (values) => {
        // change() asks before the server cancels this animal's reminders
        await change('POST', `/animals/${id}/status`, values);
        scheduleReminders();
        nav.back();
      }} />
    </Screen>
  );
}

export function DistributorsScreen() {
  const [state, setState] = useState(0);
  const query = useApi<Distributors>(`/distributors${state ? `?state=${state}` : ''}`);
  return (
    <Screen>
      <Loaded query={query}>
        {(data) => (
          <>
            <Chips value={state || data.state_id} onChange={setState} options={data.states.map((s) => ({ id: s.id, label: s.name }))} />
            {data.items.length ? data.items.map((d) => (
              <Card key={d.id}>
                <T v="label">{d.name}</T>
                {!!d.address && <T v="caption" muted>{d.address}</T>}
                {!!d.phone && <Button kind="secondary" title={`Call ${d.phone}`} onPress={() => Linking.openURL(`tel:${d.phone}`)} />}
              </Card>
            )) : <Empty text="No listed distributor here yet." />}
          </>
        )}
      </Loaded>
    </Screen>
  );
}
