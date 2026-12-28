/**
 * Voice and video calls. Expo Go cannot hold a call, so the phone's browser does: the server gives a one-time
 * address that opens this call and nothing else. The ring itself shows here, over whatever is open.
 */
import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Alert, AppState, Linking, Modal, Vibration, View } from 'react-native';
import Animated, { useReducedMotion, ZoomIn } from 'react-native-reanimated';

import { send } from '../api/client';
import type { Call, Id } from '../api/types';
import { Button, Card, Icon, T } from '../components/ui';
import { refreshAll } from '../features/queries';
import { radius, space, useColors } from '../theme';

const failed = (error: unknown) => Alert.alert('Call', (error as Error).message);

const openCall = async (id: Id) => Linking.openURL((await send<{ url: string }>('POST', `/calls/${id}/link`, {})).url);

/** `about` is the case or the booked video call it belongs to. */
export async function placeCall(kind: Call['kind'], about: { case_id: Id } | { appointment_id: Id }) {
  try {
    await openCall((await send<Call>('POST', '/calls', { kind, ...about })).id);
  } catch (error) {
    failed(error);
  }
  refreshAll();
}

export function CallButtons({ caseId }: { caseId: Id }) {
  const [busy, setBusy] = useState(false);
  const place = async (kind: Call['kind']) => {
    setBusy(true);
    await placeCall(kind, { case_id: caseId });
    setBusy(false);
  };
  return (
    <Card>
      <View style={{ flexDirection: 'row', gap: space[3] }}>
        <View style={{ flex: 1 }}><Button kind="secondary" icon="phone" title="Voice call" disabled={busy} onPress={() => place('voice')} /></View>
        <View style={{ flex: 1 }}><Button kind="secondary" icon="video" title="Video call" disabled={busy} onPress={() => place('video')} /></View>
      </View>
      <T v="caption" muted>The call opens in your browser. It is not recorded.</T>
    </Card>
  );
}

const RING = [0, 600, 1400];

export function CallRing() {
  const colors = useColors();
  const still = useReducedMotion();
  const [front, setFront] = useState(true);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const watch = AppState.addEventListener('change', (state) => setFront(state === 'active'));
    return () => watch.remove();
  }, []);
  // every 5 seconds only while a call could come in: calls are on for a case, or a booked video call is near
  const query = useQuery({
    queryKey: ['call'], enabled: front, staleTime: 0, gcTime: 0,
    queryFn: () => send<{ call: Call | null; expecting: boolean }>('GET', '/calls/current'),
    refetchInterval: (q) => (q.state.data?.expecting ? 5000 : 60000),
  });
  const call = query.data?.call;
  const ringing = front && call?.state === 'ringing' && !call.mine ? call : null;
  useEffect(() => {
    if (!ringing || still) return;
    Vibration.vibrate(RING, true);
    return () => Vibration.cancel();
  }, [ringing?.id, still]);

  const act = async (work: () => Promise<unknown>) => {
    Vibration.cancel();
    setBusy(true);
    await work().catch(failed);
    await query.refetch();
    setBusy(false);
    refreshAll();
  };
  if (!ringing) return null;
  const decline = () => act(() => send('POST', `/calls/${ringing.id}/end`, {}));
  return (
    <Modal visible transparent animationType={still ? 'none' : 'fade'} onRequestClose={decline}>
      <View accessibilityViewIsModal style={{ flex: 1, backgroundColor: colors.scrim, alignItems: 'center', justifyContent: 'center', padding: space[4] }}>
        <Animated.View entering={still ? undefined : ZoomIn} style={{ width: '100%', maxWidth: 360, gap: space[3], alignItems: 'center', padding: space[6], borderRadius: radius.lg, backgroundColor: colors.card }}>
          <View style={{ width: 96, height: 96, borderRadius: 48, backgroundColor: colors.primary, alignItems: 'center', justifyContent: 'center' }}>
            <Icon name={ringing.kind === 'video' ? 'video' : 'phone'} size={40} color={colors['on-primary']} />
          </View>
          <T v="h2">{ringing.name}</T>
          <T muted>{ringing.kind_label} · opens in your browser</T>
          <View style={{ alignSelf: 'stretch', gap: space[2] }}>
            <Button title="Answer" busy={busy} onPress={() => act(() => openCall(ringing.id))} />
            <Button kind="danger" title="Decline" disabled={busy} onPress={decline} />
          </View>
        </Animated.View>
      </View>
    </Modal>
  );
}
