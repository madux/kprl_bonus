/** Appointments: the list, booking and one booking. Needs a connection, so nothing goes through the outbox. */
import * as Crypto from 'expo-crypto';
import { useEffect, useRef, useState } from 'react';
import { Alert, AppState, Linking, ScrollView, TextInput, View } from 'react-native';
import Animated, { ZoomIn, useReducedMotion } from 'react-native-reanimated';

import { send } from '../api/client';
import type { Appointment, AppointmentOptions, Id } from '../api/types';
import { Button, Card, Chips, Empty, Heading, Loaded, Press, Row, Screen, T } from '../components/ui';
import { openPdf } from '../features/media';
import { refreshAll, useApi } from '../features/queries';
import { lagos, naira } from '../lib/format';
import { radius, space, textStyle, useColors } from '../theme';
import { placeCall } from './calls';
import { useNav, useParams } from './shared';

const failed = (error: unknown) => Alert.alert('Not done', (error as Error).message);

export function AppointmentsScreen() {
  const nav = useNav();
  const query = useApi<{ items: Appointment[] }>('/appointments');
  return (
    <Screen onRefresh={() => refreshAll()}>
      <Button title="Book an appointment" icon="calendar" onPress={() => nav.go('AppointmentForm')} />
      <Loaded query={query} rows={3}>
        {(data) => !data.items.length ? <Empty text="No appointments yet." /> : (
          <>
            {data.items.map((a) => (
              <Card key={a.id}>
                <Row title={lagos(a.start).full} sub={`${a.status_label} · ${a.type_label} · ${a.vet}`} icon="calendar"
                  onPress={() => nav.go('Appointment', { id: a.id })} />
              </Card>
            ))}
          </>
        )}
      </Loaded>
    </Screen>
  );
}

function Pick({ on, onPress, title, sub }: { on: boolean; onPress: () => void; title: string; sub: string }) {
  const colors = useColors();
  return (
    <Press onPress={onPress} label={`${title}, ${sub}${on ? ', chosen' : ''}`}
      style={{ minWidth: 96, minHeight: 56, alignItems: 'center', justifyContent: 'center', padding: space[2], borderWidth: 1, borderRadius: radius.md,
        borderColor: on ? colors.primary : colors.border, backgroundColor: on ? colors['primary-tint'] : colors.card }}>
      <T v="label">{title}</T>
      <T v="caption" muted>{sub}</T>
    </Press>
  );
}

export function AppointmentFormScreen() {
  const nav = useNav();
  const colors = useColors();
  const still = useReducedMotion();
  const { caseId } = useParams<{ caseId?: Id }>();
  const [type, setType] = useState<'phone' | 'video' | 'visit'>('phone');
  const [farm, setFarm] = useState<Id | null>(null);
  const [day, setDay] = useState('');
  const [slot, setSlot] = useState<Id | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const key = useRef(Crypto.randomUUID());
  const params = [caseId && `consultation_id=${caseId}`, farm && `farm_id=${farm}`].filter(Boolean).join('&');
  const query = useApi<AppointmentOptions>(`/appointments/options?${params}`);

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={query}>
        {(o) => {
          const free = o.slots.filter((s) => s.types.includes(type));
          const days = [...new Map(free.map((s) => [lagos(s.start).key, lagos(s.start)])).values()];
          const current = days.find((d) => d.key === day) ?? days[0];
          const chosen = free.find((s) => s.id === slot);
          const fee = o.types.find((t) => t.id === type)?.fee_kobo ?? 0;

          const book = async () => {
            setBusy(true);
            try {
              const result = await send<{ id: Id; pay_url: string | null }>('POST', '/appointments',
                { slot_id: slot, type, note, farm_id: type === 'visit' ? o.farm_id : null, consultation_id: caseId ?? null }, { key: key.current });
              await refreshAll();
              nav.replace('Appointment', { id: result.id });
              if (result.pay_url) await Linking.openURL(result.pay_url);
            } catch (error) {
              key.current = Crypto.randomUUID();
              failed(error);
              setSlot(null);
              setBusy(false);
              await refreshAll();
            }
          };

          return (
            <>
              <Chips options={o.types.map((t) => ({ id: t.id, label: t.label }))} value={type} onChange={(v) => { setType(v); setSlot(null); }} />
              <T muted>{fee ? `Fee: ${naira(fee)}` : 'Free'}</T>
              {type === 'video' && <T muted>Video calls are not inside the app yet. The professional will send you the details.</T>}
              {type === 'visit' && (o.farms.length
                ? <Chips options={o.farms.map((f) => ({ id: f.id, label: f.state ? `${f.name} · ${f.state}` : f.name }))} value={o.farm_id}
                    onChange={(id) => { setFarm(id); setSlot(null); }} />
                : <T muted>Add your farm, with its state, to book a visit.</T>)}
              {!!o.case_vet && <T muted>Times with {o.case_vet}, who has your case.</T>}

              {!current ? <Empty text="No free times. Try another kind, or look again later." /> : (
                <>
                  <Heading>When</Heading>
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: space[2] }}>
                    {days.map((d) => <Pick key={d.key} on={d.key === current.key} onPress={() => { setDay(d.key); setSlot(null); }} title={d.date} sub={d.weekday} />)}
                  </ScrollView>
                  <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space[2] }}>
                    {free.filter((s) => lagos(s.start).key === current.key).map((s) => (
                      <Pick key={s.id} on={s.id === slot} onPress={() => setSlot(s.id)} title={lagos(s.start).time} sub={s.vet} />
                    ))}
                  </View>
                </>
              )}

              {chosen && (
                <Animated.View key={chosen.id} entering={still ? undefined : ZoomIn}>
                  <Card>
                    <T v="h3">{lagos(chosen.start).full}</T>
                    <T>{o.types.find((t) => t.id === type)?.label} with {chosen.vet}</T>
                    {type === 'phone' && !!o.phone && <T muted>We will use {o.phone}.</T>}
                    {type === 'video' && <T muted>The call opens from here in your browser, from 10 minutes before. It is not recorded.</T>}
                    <TextInput accessibilityLabel="What is it about? (optional)" placeholder="What is it about? (optional)" placeholderTextColor={colors['text-2']}
                      value={note} onChangeText={setNote} multiline maxLength={500}
                      style={[textStyle('body'), { minHeight: 80, textAlignVertical: 'top', borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, padding: space[3], color: colors.text }]} />
                    {!!fee && <T muted>The time is held for 30 minutes while you pay.</T>}
                    {!!fee && !o.can_pay && <T color={colors.warning}>Online payment is not set up yet. Contact KPRL.</T>}
                    <Button title={fee ? `Pay ${naira(fee)}` : 'Book'} busy={busy} disabled={!!fee && !o.can_pay} onPress={book} />
                  </Card>
                </Animated.View>
              )}
            </>
          );
        }}
      </Loaded>
    </Screen>
  );
}

export function AppointmentScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const query = useApi<Appointment>(`/appointments/${id}`);
  const [busy, setBusy] = useState(false);
  const unpaid = !!query.data?.can_pay;

  // back from Paystack's page: the server asks Paystack, the phone never decides
  useEffect(() => {
    if (!unpaid) return;
    const verify = () => send('POST', `/appointments/${id}/verify`, {}).then(() => refreshAll()).catch(() => {});
    verify();
    const watch = AppState.addEventListener('change', (state) => state === 'active' && verify());
    return () => watch.remove();
  }, [id, unpaid]);

  const act = async (action: 'pay' | 'cancel') => {
    setBusy(true);
    try {
      const result = await send<{ pay_url?: string }>('POST', `/appointments/${id}/${action}`, {});
      if (result.pay_url) await Linking.openURL(result.pay_url);
    } catch (error) {
      failed(error);
    }
    await refreshAll();
    setBusy(false);
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={query}>
        {(a) => (
          <>
            <T v="h2">{lagos(a.start).full}</T>
            <T muted>Nigeria time · until {lagos(a.end).time} · {a.status_label}</T>
            <Card>
              <T>{a.type_label} with {a.vet}</T>
              {!!a.farm && <T>Farm: {a.farm}</T>}
              {!!a.fee_kobo && <T>{a.paid ? 'Paid' : 'Fee'}: {naira(a.fee_kobo)}</T>}
              {!!a.note && <T muted>{a.note}</T>}
            </Card>
            {a.type === 'video' && a.status === 'booked' && (a.can_join
              ? <Button title="Join the video call" icon="video" onPress={() => placeCall('video', { appointment_id: a.id })} />
              : <T muted>You can join here from 10 minutes before the time. Calls are not recorded.</T>)}
            {a.can_pay && (
              <Card>
                {!!a.hold_until && <T>This time is held until {lagos(a.hold_until).time}. We have not received the payment yet.</T>}
                <Button title={`Pay ${naira(a.fee_kobo)}`} busy={busy} onPress={() => act('pay')} />
              </Card>
            )}
            {a.refund_due && <Card tone="info"><T>KPRL will refund your fee.</T></Card>}
            {!!a.case_id && <Button kind="secondary" title="Open the case" onPress={() => nav.go('Case', { id: a.case_id })} />}
            {!!a.invoice_url && <Button kind="secondary" title="Download invoice (PDF)" icon="file" onPress={() => openPdf(a.invoice_url!, 'invoice.pdf').catch(failed)} />}
            {a.can_cancel
              ? <Button kind="text" title="Cancel appointment" disabled={busy} onPress={() => act('cancel')} />
              : a.status === 'booked' && <T muted>It is less than 2 hours away, so it can no longer be cancelled here.</T>}
          </>
        )}
      </Loaded>
    </Screen>
  );
}
