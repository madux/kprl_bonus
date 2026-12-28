import * as Crypto from 'expo-crypto';
import { useMemo, useState } from 'react';
import { Alert, Linking, View } from 'react-native';

import { send } from '../api/client';
import type { Case, CaseCard, CaseOptions, Id } from '../api/types';
import { ask, Field, Form } from '../components/Form';
import { Button, Card, Chips, Empty, Heading, Loaded, Photo, Row, Screen, Stagger, T } from '../components/ui';
import { pickFile } from '../features/media';
import { refreshAll, useApi, usePaged } from '../features/queries';
import { day } from '../lib/format';
import { useSession } from '../store/session';
import { space } from '../theme';
import { AskAssistant } from './assistant';
import { CallButtons } from './calls';
import { useNav, useParams } from './shared';

const failed = (title: string) => (error: unknown) => Alert.alert(title, (error as Error).message);

export function VetScreen() {
  const nav = useNav();
  const pro = useSession((s) => !!s.user?.pro);
  const [tab, setTab] = useState<'open' | 'closed'>('open');
  const list = usePaged<CaseCard>(`/consultations?tab=${tab}`);
  return (
    <Screen onRefresh={() => list.refetch()} refreshing={list.isRefetching}>
      {pro && <Button title="Pro mode" icon="grid" onPress={() => nav.go('Pro')} />}
      <Button title="Ask a vet" icon="send" onPress={() => nav.go('CaseForm')} />
      <Button kind="secondary" title="Appointments" icon="calendar" onPress={() => nav.go('Appointments')} />
      <AskAssistant />
      <Chips value={tab} onChange={setTab} options={[{ id: 'open', label: 'Open' }, { id: 'closed', label: 'Closed' }]} />
      <Loaded query={list}>
        {() => list.items.length ? (
          <>
            {list.items.map((c, i) => (
              <Stagger key={c.id} index={i}>
                <Card tone={c.unread ? 'info' : undefined} onPress={() => nav.go('Case', { id: c.id })}>
                  <T v="label">{c.subject ?? 'Draft request'}</T>
                  <T v="caption" muted>{[c.state_label, c.about?.name, day(c.time)].filter(Boolean).join(' · ')}</T>
                  {!!c.preview && <T v="caption" lines={2}>{c.preview}</T>}
                </Card>
              </Stagger>
            ))}
            {list.hasNextPage && <Button kind="text" title="Show more" onPress={list.more} />}
          </>
        ) : <Empty text="No requests yet." />}
      </Loaded>
    </Screen>
  );
}

export function CaseFormScreen() {
  const nav = useNav();
  const { productId, subject, draftId } = useParams<{ productId?: Id; subject?: string; draftId?: Id }>();
  const options = useApi<CaseOptions>('/consultations/options');
  // a case the assistant prepared: the customer's words are already in it
  const prepared = useApi<Case>(`/consultations/${draftId}`, !!draftId);
  const [draft, setDraft] = useState<number | null>(draftId ?? null);
  const [photos, setPhotos] = useState(0);
  const fields = useMemo<Field[]>(() => [
    { name: 'subject_key', label: 'Who is this about', type: 'choice', options: (options.data?.subjects ?? []).map((s) => ({ id: `${s.kind}:${s.id}`, label: s.name })) },
    ...(productId ? [] : [{ name: 'category', label: 'What is it about', type: 'choice' as const, required: true, options: options.data?.categories }]),
    { name: 'subject', label: 'Short title', required: true },
    { name: 'description', label: 'What is happening', type: 'multiline', required: true },
    { name: 'urgency_user', label: 'How urgent', type: 'choice', options: options.data?.urgencies },
    { name: 'consent_history', label: 'Let the vet see the health records for this animal or farm', type: 'switch' },
  ], [options.data, productId]);

  const create = async (body: object) => {
    const made = await send<Case>('POST', '/consultations', productId ? { ...body, product_id: productId } : body);
    setDraft(made.id);
    return made.id;
  };
  const addPhoto = async () => {
    const form = await pickFile(true);
    if (!form) return;
    try {
      const id = draft ?? (await create({}));
      await send('POST', `/consultations/${id}/files`, form);
      setPhotos((n) => n + 1);
    } catch (error) {
      failed('File not sent')(error);
    }
  };

  return (
    <Screen>
      {options.data && !options.data.open_now && <Card tone="info"><T>Vets are away now. They will reply when they are back.</T></Card>}
      {options.data?.suspended ? <Empty text="Ask a Vet is not available on this account. Contact KPRL support." /> : (
        <Loaded query={draftId && !prepared.data ? { data: undefined, error: prepared.error, refetch: prepared.refetch } : options}>
          {() => (
            <Form fields={fields} initial={{ subject: prepared.data?.subject ?? subject ?? '', description: prepared.data?.description ?? '', category: prepared.data?.category ?? undefined }} submit="Send to a vet" onSubmit={async ({ subject_key, consent_history, ...values }) => {
              const [kind, id] = String(subject_key || 'none:0').split(':');
              const body = { ...values, subject_kind: kind, subject_id: Number(id) };
              const caseId = draft ?? (await create(body));
              if (draft) await send('PATCH', `/consultations/${caseId}`, body);
              await send('POST', `/consultations/${caseId}/submit`, { consent_history });
              refreshAll();
              nav.replace('Case', { id: caseId });
            }}>
              <Button kind="secondary" title={photos ? `Add another photo or video (${photos} added)` : 'Add a photo or video'} onPress={addPhoto} />
            </Form>
          )}
        </Loaded>
      )}
    </Screen>
  );
}

export function CaseScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const query = useApi<Case>(`/consultations/${id}`);
  const phone = useSession((s) => s.config?.support_phone);
  const [round, setRound] = useState(0);
  const open = (state: string) => !['draft', 'resolved', 'closed', 'cancelled'].includes(state);
  const act = async (action: string, body: object = {}) => {
    try {
      await send('POST', `/consultations/${id}/${action}`, body);
      refreshAll();
    } catch (error) {
      failed('Not saved')(error);
    }
  };

  return (
    <Screen onRefresh={() => query.refetch()} refreshing={query.isRefetching}>
      <Loaded query={query}>
        {(c) => (
          <>
            <T v="h2">{c.subject ?? 'Draft request'}</T>
            <T muted>{[c.reference, c.state_label, c.about?.name].filter(Boolean).join(' · ')}</T>
            {c.can_call && <CallButtons caseId={c.id} />}
            {!!c.description && <Card><T>{c.description}</T></Card>}
            {c.files.filter((f) => f.mimetype.startsWith('image/')).map((f) => <Photo key={f.id} path={f.url} height={180} />)}
            {c.messages.map((m) => (
              <Card key={m.id} tone={m.author === 'professional' ? 'info' : undefined}>
                <T v="overline" muted>{m.name ?? (m.author === 'customer' ? 'You' : 'KachCare')} · {day(m.date)}</T>
                <T>{m.body}</T>
                {!!m.product && <Row title={m.product.name} sub={m.product.category_label} icon="shield" onPress={() => nav.go('Product', { id: m.product!.id })} />}
                {m.files.filter((f) => f.mimetype.startsWith('image/')).map((f) => <Photo key={f.id} path={f.url} height={180} />)}
              </Card>
            ))}
            {c.outcome && (
              <>
                <Heading>Outcome</Heading>
                <Card tone="success"><T>{c.outcome.summary}</T></Card>
              </>
            )}
            {open(c.state) && (
              <View style={{ gap: space[3] }}>
                <Form key={round} fields={[{ name: 'body', label: 'Your message', type: 'multiline', required: true }]} submit="Send"
                  onSubmit={async (v) => {
                    await send('POST', `/consultations/${id}/messages`, { ...v, client_uuid: Crypto.randomUUID() });
                    setRound((n) => n + 1);
                    refreshAll();
                  }} />
                <Button kind="secondary" title="Send a photo or video" onPress={async () => {
                  const form = await pickFile(true);
                  if (!form) return;
                  try {
                    const file = await send<{ id: number }>('POST', `/consultations/${id}/files`, form);
                    await send('POST', `/consultations/${id}/messages`, { attachment_ids: [file.id], client_uuid: Crypto.randomUUID() });
                    refreshAll();
                  } catch (error) {
                    failed('File not sent')(error);
                  }
                }} />
                <Button kind="secondary" title="Book an appointment" icon="calendar" onPress={() => nav.go('AppointmentForm', { caseId: c.id })} />
                <Button kind="danger" title="Cancel request" onPress={async () => { if (await ask('Cancel this request?')) await act('cancel'); }} />
              </View>
            )}
            {['resolved', 'closed'].includes(c.state) && !c.rating && (
              <Card>
                <T v="label">Rate the help you got</T>
                <Chips value={null} options={[1, 2, 3, 4, 5].map((n) => ({ id: n, label: '★'.repeat(n) }))} onChange={(rating) => act('rating', { rating })} />
              </Card>
            )}
            {c.can_reopen && <Button kind="secondary" title="Reopen" onPress={() => act('reopen')} />}
            {!!phone && <Button kind="text" title={`Call KPRL: ${phone}`} onPress={() => Linking.openURL(`tel:${phone}`)} />}
          </>
        )}
      </Loaded>
    </Screen>
  );
}
