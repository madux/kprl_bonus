/** Pro mode for KPRL professionals: queues, one case, reply, notes, request info and resolve. The rest is on the web. */
import { useQuery } from '@tanstack/react-query';
import * as Crypto from 'expo-crypto';
import { useRef, useState } from 'react';
import { Alert, Linking, View } from 'react-native';
import Animated, { LinearTransition, useReducedMotion } from 'react-native-reanimated';

import { send } from '../api/client';
import type { Id, ProAppointment, ProCase, ProOptions, ProQueue, ProRow, ProSummary } from '../api/types';
import { ask, Form } from '../components/Form';
import { Button, Card, Chips, Empty, Heading, Loaded, Photo, Row, Screen, Sheet, T } from '../components/ui';
import { refreshAll, useApi } from '../features/queries';
import { count, day, lagos, span } from '../lib/format';
import { space, useColors } from '../theme';
import { CallButtons, placeCall } from './calls';
import { useNav, useParams } from './shared';

const POLL_MS = 15000;
const QUEUES: { id: ProQueue; label: string; manager?: boolean }[] = [
  { id: 'new', label: 'New' }, { id: 'mine', label: 'Mine' }, { id: 'awaiting', label: 'Awaiting customer' },
  { id: 'appointments', label: 'Appointments' }, { id: 'resolved', label: 'Resolved (7 days)' }, { id: 'all', label: 'All cases', manager: true },
];
const failed = (error: unknown) => Alert.alert('Not done', (error as Error).message);

/** Asks again every 15 seconds while the screen is open. Never kept on the phone: these are other people's records. */
export function useLive<T>(path: string, first = path) {
  const opened = useRef(false);
  return useQuery({
    queryKey: ['pro', path], refetchInterval: POLL_MS, staleTime: 0, gcTime: 0,
    queryFn: async () => {
      const data = await send<T>('GET', opened.current ? path : first);
      opened.current = true;
      return data;
    },
  });
}

function Sla({ row }: { row: ProRow }) {
  const colors = useColors();
  if (!row.sla) return null;
  const left = row.due ? new Date(row.due).getTime() - Date.now() : 0;
  const text = row.sla === 'met' ? 'Answered' : left < 0 ? `Late ${span(left)}` : `${span(left)} left`;
  const ink = row.sla === 'breached' ? colors.danger : row.sla === 'warning' ? colors.warning : row.sla === 'met' ? colors.success : colors['text-2'];
  return <T v="caption" color={ink}>{text}</T>;
}

export function ProScreen() {
  const nav = useNav();
  const still = useReducedMotion();
  const params = useParams<{ queue?: ProQueue }>();
  const [queue, setQueue] = useState<ProQueue>(params.queue ?? 'new');
  const summary = useLive<ProSummary>('/pro/summary');
  const list = useLive<{ items: (ProRow | ProAppointment)[] }>(`/pro/queue?queue=${queue}`);
  const counts = summary.data?.counts;

  const act = async (id: Id, action: 'done' | 'cancel') => {
    if (action === 'cancel' && !(await ask('Cancel this appointment? The customer will be told.'))) return;
    await send('POST', `/pro/appointments/${id}/${action}`, {}).catch(failed);
    refreshAll();
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={summary} rows={1}>
        {({ kpis }) => (
          <Card tone={kpis.breaching ? 'danger' : undefined}>
            <T v="label">{kpis.open} open · {kpis.unassigned} unassigned · {kpis.breaching} breaching SLA</T>
            <T v="caption" muted>
              {kpis.mine} mine · first response today {kpis.first_reply_minutes === null ? '–' : span(kpis.first_reply_minutes * 60000)} · rating {kpis.rating ?? '–'}
            </T>
          </Card>
        )}
      </Loaded>
      <Chips value={queue} onChange={setQueue}
        options={QUEUES.filter((q) => !q.manager || summary.data?.is_manager).map((q) => ({ id: q.id, label: counts?.[q.id] ? `${q.label} ${counts[q.id]}` : q.label }))} />
      <Loaded query={list}>
        {({ items }) => !items.length ? <Empty text="Nothing here." /> : (
          <>
            {items.map((item) => (
              <Animated.View key={item.id} layout={still ? undefined : LinearTransition}>
                {'start' in item ? (
                  <Card>
                    <Row title={lagos(item.start).full} sub={[item.customer, item.type_label, item.farm].filter(Boolean).join(' · ')} icon="calendar"
                      onPress={item.case_id ? () => nav.go('ProCase', { id: item.case_id }) : undefined} />
                    {!!item.note && <T muted>{item.note}</T>}
                    {item.can_join && <Button title="Join the video call" icon="video" onPress={() => placeCall('video', { appointment_id: item.id })} />}
                    <Button kind="secondary" title="Mark done" onPress={() => act(item.id, 'done')} />
                    <Button kind="text" title="Cancel appointment" onPress={() => act(item.id, 'cancel')} />
                  </Card>
                ) : (
                  <Card tone={item.urgency === 'urgent' ? 'danger' : undefined} onPress={() => nav.go('ProCase', { id: item.id })}>
                    <T v="label">{item.unread ? '● ' : ''}{item.subject ?? item.reference}</T>
                    <T v="caption" muted>{[item.reference, item.customer, item.about].filter(Boolean).join(' · ')}</T>
                    <View style={{ flexDirection: 'row', gap: space[3], flexWrap: 'wrap' }}>
                      <T v="caption">{item.urgency_label}</T>
                      <Sla row={item} />
                      {!!item.submitted_on && <T v="caption" muted>Waited {span(Date.now() - new Date(item.submitted_on).getTime())}</T>}
                    </View>
                  </Card>
                )}
              </Animated.View>
            ))}
          </>
        )}
      </Loaded>
    </Screen>
  );
}

export function ProCaseScreen() {
  const colors = useColors();
  const { id } = useParams<{ id: Id }>();
  const path = `/pro/cases/${id}`;
  // opening is audited; the server is told when a request is only the open screen asking again
  const query = useLive<ProCase>(`${path}?poll=1`, path);
  const options = useApi<ProOptions>('/pro/options');
  const [round, setRound] = useState(0);
  const [resolving, setResolving] = useState(false);
  const [busy, setBusy] = useState(false);

  const act = async <R,>(action: string, body: object = {}) => {
    setBusy(true);
    try {
      return await send<R>('POST', `${path}/${action}`, body);
    } catch (error) {
      failed(error);
      return null;
    } finally {
      setBusy(false);
      refreshAll();
    }
  };
  const call = async () => {
    const result = await act<{ phone: string }>('call');
    if (result) await Linking.openURL(`tel:${result.phone.replace(/[^\d+]/g, '')}`).catch(() => Alert.alert('Customer', result.phone));
  };

  return (
    <Screen onRefresh={() => query.refetch()}>
      <Loaded query={query}>
        {(c) => (
          <>
            <T v="h2">{c.subject ?? c.reference}</T>
            <T muted>{[c.reference, c.state_label, c.urgency_label, c.assignee].filter(Boolean).join(' · ')}</T>
            <Sla row={c} />
            {!!c.flag && <Card tone="danger"><T>Flagged for reporting: suspected {c.flag.disease}.</T></Card>}
            {c.can_claim && <Button title="Claim" busy={busy} onPress={() => act('claim')} />}

            <Card>
              <T v="label">{c.customer_card.name}</T>
              <T v="caption" muted>{[c.customer_card.account_type, c.customer_card.location, c.customer_card.phone].filter(Boolean).join(' · ')}</T>
              {!!c.customer_card.phone && <Button kind="secondary" title="Call by phone" disabled={busy} onPress={call} />}
              {c.own && c.open && (
                <Button kind="text" title={c.calls_enabled ? 'Turn off calls in KachCare' : 'Allow calls in KachCare'} disabled={busy}
                  onPress={() => act('calls', { enabled: !c.calls_enabled })} />
              )}
            </Card>

            {c.can_call && <CallButtons caseId={c.id} />}

            <Card>
              <T>{c.description}</T>
              {c.symptoms.length > 0 && <T v="caption" muted>Signs: {c.symptoms.join(', ')}</T>}
              {!!(c.affected_count || c.dead_count) && <T v="caption" muted>{c.affected_count ?? 0} sick · {c.dead_count ?? 0} died</T>}
              {c.files.filter((f) => f.mimetype.startsWith('image/')).map((f) => <Photo key={f.id} path={f.url} height={180} />)}
            </Card>

            {c.assistant_chat?.length > 0 && (
              <Card>
                <T v="label">Chat with the AI assistant before this request</T>
                {c.assistant_chat.map((m) => <T key={m.id} v="caption">{`${m.from === 'customer' ? 'Customer' : 'AI assistant'}: ${m.text}`}</T>)}
              </Card>
            )}

            {!!c.history && (
              <Card>
                <T v="label">{c.history.about.line}</T>
                {!c.history.shared ? <T muted>Health history not shared by the customer.</T> : (
                  <>
                    {!!c.history.allergies && <T color={colors.danger}>Allergies: {c.history.allergies}</T>}
                    {c.history.facts.map((f) => <T key={f.label} v="caption" muted>{f.label}: {f.value}</T>)}
                    {c.history.days.slice(0, 5).map((d) => <T key={d.id} v="caption">{day(d.date)}: {count(d.mortality)} died</T>)}
                    {c.history.events.slice(0, 5).map((e) => (
                      <T key={e.id} v="caption">{day(e.date)}: {[e.type_label, e.product_name, e.condition].filter(Boolean).join(' · ')}</T>
                    ))}
                    {c.history.previous.slice(0, 3).map((p) => <T key={p.id} v="caption" muted>{p.reference}: {p.outcome ?? p.state_label}</T>)}
                  </>
                )}
              </Card>
            )}

            <Heading>Conversation</Heading>
            {c.messages.map((m) => (
              <Card key={m.id} tone={m.internal ? 'warning' : m.author === 'professional' ? 'info' : undefined}>
                <T v="overline" muted>{m.internal ? 'Internal note · ' : ''}{m.name ?? (m.author === 'customer' ? c.customer_card.name : 'KachCare')} · {day(m.date)}</T>
                <T>{m.body}</T>
                {!!m.product && <T v="label">{m.product.name}</T>}
                {m.recommendation.map((r) => <T key={r.id} v="caption">{[r.product, r.description, r.dose, r.duration].filter(Boolean).join(' · ')}</T>)}
                {m.files.filter((f) => f.mimetype.startsWith('image/')).map((f) => <Photo key={f.id} path={f.url} height={180} />)}
              </Card>
            ))}

            {c.can_work && (
              <>
                <Form key={round} submit="Send" fields={[
                  { name: 'body', label: 'Message', type: 'multiline', required: true },
                  { name: 'kind', label: 'Send as', type: 'choice', required: true, options: [
                    { id: 'reply', label: 'Reply' }, { id: 'wait', label: 'Request info' }, { id: 'internal', label: 'Internal note' }] },
                ]} initial={{ kind: 'reply' }}
                  onSubmit={async ({ body, kind }) => {
                    await send('POST', `${path}/messages`, { body, wait: kind === 'wait', internal: kind === 'internal', client_uuid: Crypto.randomUUID() });
                    setRound((n) => n + 1);
                    refreshAll();
                  }} />
                <Button kind="secondary" title="Resolve" icon="check" onPress={() => setResolving(true)} />
              </>
            )}
            {!!c.outcome && <Card tone="success"><T v="label">Outcome{c.outcome.category ? `: ${c.outcome.category}` : ''}</T><T>{c.outcome.summary}</T></Card>}
          </>
        )}
      </Loaded>
      <Sheet open={resolving} onClose={() => setResolving(false)} title="Resolve the case">
        <Form submit="Resolve" fields={[
          { name: 'summary', label: 'Outcome for the customer', type: 'multiline', required: true, hint: `At least ${options.data?.outcome_length ?? 30} characters. The customer sees this.` },
          { name: 'category', label: 'Kind of outcome', type: 'choice', required: true, options: options.data?.outcomes ?? [] },
        ]}
          onSubmit={async (values) => {
            await send('POST', `${path}/resolve`, values);
            setResolving(false);
            refreshAll();
          }} />
      </Sheet>
    </Screen>
  );
}
