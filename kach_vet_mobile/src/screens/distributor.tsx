/** Orders offered to a distributor, and the ones they are fulfilling. The same steps as /app/distributor on the web. */
import { useState } from 'react';
import { Alert, Linking } from 'react-native';
import Animated, { LinearTransition, useReducedMotion, ZoomIn } from 'react-native-reanimated';

import { ApiError, send } from '../api/client';
import type { DistributorOrder, DistributorOrders, DistributorStep, Id, StockSource } from '../api/types';
import { Form } from '../components/Form';
import { Button, Card, Chips, Empty, Heading, Loaded, Row, Screen, Sheet, T } from '../components/ui';
import { refreshAll } from '../features/queries';
import { day, lagos, naira, span } from '../lib/format';
import { useColors } from '../theme';
import { useLive } from './pro';
import { useNav, useParams } from './shared';
import { Choice, Line } from './shop';

type Queue = 'new' | 'active' | 'done';
const EMPTY: Record<Queue, string> = { new: 'No orders to confirm.', active: 'No orders in progress.', done: 'No delivered orders yet.' };
const SOURCES: { id: StockSource; title: string; sub: string }[] = [
  { id: 'own', title: 'My own stock', sub: 'You pack and send it. KPRL settles with you afterwards.' },
  { id: 'kprl', title: "KPRL's warehouse", sub: 'KPRL packs and sends it. You confirm the delivery.' },
];

const left = (until: string) => {
  const ms = new Date(until).getTime() - Date.now();
  return ms > 0 ? `${span(ms)} left` : 'Time is up';
};

export function DistributorOrdersScreen() {
  const nav = useNav();
  const still = useReducedMotion();
  const [queue, setQueue] = useState<Queue>('new');
  const query = useLive<DistributorOrders>(`/distributor/orders?queue=${queue}`);
  const counts = query.data?.counts;
  const label = (text: string, count?: number) => (count ? `${text} ${count}` : text);
  return (
    <Screen onRefresh={() => refreshAll()}>
      <Chips value={queue} onChange={setQueue}
        options={[{ id: 'new', label: label('New', counts?.new) }, { id: 'active', label: label('Active', counts?.active) }, { id: 'done', label: 'Delivered' }]} />
      <Loaded query={query} rows={3}>
        {(data) => (
          <>
            {queue === 'done' && !!data.to_settle_kobo && <Card><Line label="From your own stock, not settled yet" value={naira(data.to_settle_kobo)} strong /></Card>}
            {!data.items.length && <Empty text={queue === 'new' ? `${EMPTY.new} Orders going to ${data.states.join(', ')} appear here.` : EMPTY[queue]} />}
            {data.items.map((o) => (
              <Animated.View key={o.id} layout={still ? undefined : LinearTransition}>
                <Card>
                  <Row title={`${o.name} · ${naira(o.total_kobo)}`} icon="bag" onPress={() => nav.go('DistributorOrder', { id: o.id })}
                    sub={[o.until ? left(o.until) : o.settled === null ? o.status_label : o.settled ? 'Settled' : 'To settle',
                      o.fulfilment === 'pickup' ? 'Pickup' : 'Delivery', o.area, o.summary].filter(Boolean).join(' · ')} />
                </Card>
              </Animated.View>
            ))}
          </>
        )}
      </Loaded>
    </Screen>
  );
}

export function DistributorOrderScreen() {
  const nav = useNav();
  const colors = useColors();
  const still = useReducedMotion();
  const { id } = useParams<{ id: Id }>();
  const query = useLive<DistributorOrder>(`/distributor/orders/${id}`);
  const [source, setSource] = useState<StockSource | null>(null);
  const [sheet, setSheet] = useState<'decline' | 'release' | null>(null);
  const [busy, setBusy] = useState(false);

  const act = async (step: 'confirm' | DistributorStep, body: object = {}) => {
    setBusy(true);
    try {
      await send('POST', `/distributor/orders/${id}/${step}`, body);
    } catch (error) {
      Alert.alert('Not done', (error as Error).message);
      if (error instanceof ApiError && error.code === 'conflict' && step === 'confirm') nav.back(); // somebody else has it
    }
    await refreshAll();
    setBusy(false);
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={query}>
        {(o) => {
          const next = o.steps.find((step) => step !== 'release');
          const nextLabel = next === 'packed' ? 'Mark as packed' : next === 'dispatched' ? 'Mark as sent'
            : o.fulfilment === 'pickup' ? 'The customer has collected it' : 'Mark as delivered';
          return (
            <>
              <T v="h1">{o.name}</T>
              <Animated.View key={`${o.status}${o.mine}`} entering={still ? undefined : ZoomIn} style={{ alignSelf: 'flex-start' }}>
                <T v="label" color={colors.primary}>{o.mine ? o.status_label : 'To confirm'} · {day(o.placed_on)}</T>
              </Animated.View>

              <Heading>{o.fulfilment === 'pickup' ? 'The customer collects it from you' : 'Deliver to'}</Heading>
              <Card>
                {o.contact ? (
                  <>
                    <T v="label">{o.contact.name}</T>
                    {!!o.contact.address && <T>{o.contact.address}</T>}
                    {!!o.contact.phone && <Button kind="secondary" title={`Call ${o.contact.phone}`} onPress={() => Linking.openURL(`tel:${o.contact!.phone}`)} />}
                  </>
                ) : (
                  <>
                    {o.fulfilment === 'delivery' && !!o.area && <T>{o.area}</T>}
                    <T v="caption" muted>You see the customer's name, phone and address once you confirm.</T>
                  </>
                )}
              </Card>

              <Heading>Items</Heading>
              <Card>
                {o.lines.map((l) => <Line key={l.id} label={`${l.quantity} × ${[l.name, l.pack].filter(Boolean).join(' · ')}`} value={naira(l.total_kobo)} />)}
                {!!o.delivery_kobo && <Line label="Delivery" value={naira(o.delivery_kobo)} />}
                <Line label="Total" value={naira(o.total_kobo)} strong />
                <T v="caption" muted>{o.payment === 'cod' ? 'The customer pays on delivery.' : 'The customer has paid KPRL.'}</T>
              </Card>

              {!o.mine ? (
                <>
                  <Heading>Where does the stock come from?</Heading>
                  {SOURCES.map((s) => <Choice key={s.id} on={source === s.id} onPress={() => setSource(s.id)} title={s.title} sub={s.sub} />)}
                  {!!o.until && <T v="caption" muted>Confirm before {lagos(o.until).date}, {lagos(o.until).time}. The first distributor to confirm gets the order.</T>}
                  <Button title="Confirm this order" busy={busy} disabled={!source} onPress={() => act('confirm', { source })} />
                  <Button kind="text" title="I can't take it" onPress={() => setSheet('decline')} />
                </>
              ) : (
                <>
                  <Card>
                    <T v="label">{o.source === 'own' ? 'From your own stock' : "From KPRL's warehouse"}</T>
                    <T v="caption" muted>
                      {o.source === 'own' ? (o.settled ? 'KPRL has settled this order with you.' : 'KPRL settles with you after delivery.')
                        : o.status === 'delivered' || next ? 'Sent by KPRL.' : 'KPRL is preparing it. You can mark it delivered once KPRL has sent it.'}
                    </T>
                  </Card>
                  {!!next && <Button title={nextLabel} busy={busy} onPress={() => act(next)} />}
                  {o.steps.includes('release') && <Button kind="text" title="I can no longer fulfil it" onPress={() => setSheet('release')} />}
                </>
              )}

              <Sheet open={!!sheet} onClose={() => setSheet(null)} title={sheet === 'decline' ? 'Decline this order?' : 'Give this order back?'}>
                <T>{sheet === 'decline' ? 'You will not be offered it again.' : 'It is offered to other distributors, or goes back to KPRL. You will not be offered it again.'}</T>
                <Form
                  key={sheet}
                  submit={sheet === 'decline' ? 'Decline' : 'Give it back'}
                  fields={[{ name: 'reason', label: 'Reason', type: 'multiline', required: sheet === 'release' }]}
                  onSubmit={async (values) => {
                    await send('POST', `/distributor/orders/${id}/${sheet}`, values);
                    setSheet(null);
                    nav.back();
                    refreshAll();
                  }}
                />
              </Sheet>
            </>
          );
        }}
      </Loaded>
    </Screen>
  );
}
