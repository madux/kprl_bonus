import { FlashList } from '@shopify/flash-list';
import * as Crypto from 'expo-crypto';
import { useMemo } from 'react';
import { Alert, View } from 'react-native';

import { send } from '../api/client';
import type { Animal, HealthEvent, Id, Named, Page } from '../api/types';
import { ask, Field, Form } from '../components/Form';
import { Button, Card, Empty, ErrorState, Heading, Loaded, Photo, Row, Screen, Skeleton, Stagger, T } from '../components/ui';
import { pickFile, pickPhoto } from '../features/media';
import { refreshAll, useApi, usePaged } from '../features/queries';
import { day, isoDay } from '../lib/format';
import { write } from '../store/outbox';
import { useSession } from '../store/session';
import { space, useColors } from '../theme';
import { useNav, useParams } from './shared';

export function AnimalsScreen() {
  const nav = useNav();
  const colors = useColors();
  const list = usePaged<Animal>('/animals');
  return (
    <View style={{ flex: 1, backgroundColor: colors.bg }}>
      <FlashList
        data={list.items}
        keyExtractor={(a) => String(a.id)}
        contentContainerStyle={{ padding: space[4] }}
        onEndReached={list.more}
        onRefresh={() => list.refetch()}
        refreshing={list.isRefetching}
        ListHeaderComponent={<View style={{ marginBottom: space[3], gap: space[2] }}>
          <Button title="Add an animal" icon="plus" onPress={() => nav.go('AnimalForm')} />
          <Button kind="secondary" title="My farm" icon="building" onPress={() => nav.go('Farms')} />
        </View>}
        ListEmptyComponent={
          list.isPending ? <Skeleton /> : list.error ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : <Empty text="No animals yet." />
        }
        renderItem={({ item: a, index }) => (
          <Stagger index={index}>
            <Card style={{ marginBottom: space[2] }}>
              <Row
                title={a.name}
                sub={a.waiting ? 'Waiting to be sent' : [a.species_name, a.breed_name, a.age_label].filter(Boolean).join(' · ')}
                photo={a.photo_url}
                icon="target"
                onPress={a.waiting ? undefined : () => nav.go('Animal', { id: a.id })}
              />
            </Card>
          </Stagger>
        )}
      />
    </View>
  );
}

export function AnimalScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const query = useApi<Animal>(`/animals/${id}`);
  const events = useApi<Page<HealthEvent>>(`/animals/${id}/events`);

  const photo = async () => {
    const image = await pickPhoto();
    if (!image) return;
    try {
      await send('POST', `/animals/${id}/photo`, { image });
      refreshAll();
    } catch (error) {
      Alert.alert('Photo not saved', (error as Error).message);
    }
  };
  const remove = async () => {
    if (!(await ask('Delete this animal? You can restore it for 30 days from Account.'))) return;
    try {
      await send('DELETE', `/animals/${id}`);
      refreshAll();
      nav.back();
    } catch (error) {
      Alert.alert('Not deleted', (error as Error).message);
    }
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={query}>
        {(a) => (
          <>
            <Photo path={a.photo_url} height={200} />
            <T v="h1">{a.name}</T>
            <T muted>{[a.species_name, a.breed_name, a.age_label, a.weight ? `${a.weight} kg` : null].filter(Boolean).join(' · ')}</T>
            {!!a.withdrawal_end_date && (
              <Card tone="warning"><T v="label">Withdrawal period until {day(a.withdrawal_end_date)}. Do not sell meat, milk or eggs before then.</T></Card>
            )}
            {a.check_label && <Card tone="warning"><T>Check the product label for the withdrawal period.</T></Card>}
            {!!a.allergy_list?.length && <Card tone="danger"><T v="label">Allergies: {a.allergy_list.map((x) => x.substance).join(', ')}</T></Card>}
            <Button title="Add health record" icon="plus" onPress={() => nav.go('EventForm', { animalId: a.id, speciesId: a.species_id })} />
            <Button kind="secondary" title="Edit details" onPress={() => nav.go('AnimalForm', { id: a.id })} />
            <Button kind="secondary" title="Change photo" onPress={photo} />
            <Button kind="secondary" title="Sold, given away or died" onPress={() => nav.go('AnimalStatus', { id: a.id })} />

            <Heading>Health history</Heading>
            <Loaded query={events} rows={2}>
              {(page) => page.items.length ? (
                <>
                  {page.items.map((e) => (
                    <Card key={e.id}>
                      <T v="label">{e.type_label}{e.product_name ? ` · ${e.product_name}` : ''}</T>
                      <T v="caption" muted>{day(e.date)}{e.waiting ? ' · waiting to be sent' : ''}</T>
                      {!!e.notes && <T>{e.notes}</T>}
                      {e.files?.filter((f) => f.mimetype.startsWith('image/')).map((f) => <Photo key={f.id} path={f.url} height={160} />)}
                      {e.editable && typeof e.id === 'number' && (
                        <Button kind="text" title="Edit record" onPress={() => nav.go('EventForm', { animalId: a.id, speciesId: a.species_id, event: e })} />
                      )}
                      {e.editable && typeof e.id === 'number' && (
                        <Button kind="text" title="Add a photo" onPress={async () => {
                          const form = await pickFile();
                          if (!form) return;
                          try {
                            await send('POST', `/events/${e.id}/documents`, form);
                            refreshAll();
                          } catch (error) {
                            Alert.alert('Photo not sent', (error as Error).message);
                          }
                        }} />
                      )}
                    </Card>
                  ))}
                </>
              ) : <T muted>No health records yet.</T>}
            </Loaded>
            {!!a.guidelines?.length && (
              <>
                <Heading>Care guidelines</Heading>
                <Card>{a.guidelines.map((g) => <T key={g}>• {g}</T>)}</Card>
              </>
            )}
            <Button kind="danger" title="Delete animal" onPress={remove} />
          </>
        )}
      </Loaded>
    </Screen>
  );
}

const SEX = [{ id: 'female', label: 'Female' }, { id: 'male', label: 'Male' }, { id: 'unknown', label: 'Not sure' }];

export function AnimalFormScreen() {
  const nav = useNav();
  const { id } = useParams<{ id?: Id }>();
  const current = useApi<Animal>(`/animals/${id}`, !!id);
  if (id && !current.data) return <Screen><Loaded query={current}>{() => null}</Loaded></Screen>;
  return <AnimalFields animal={current.data} onDone={() => nav.back()} />;
}

function AnimalFields({ animal, onDone }: { animal?: Animal; onDone: () => void }) {
  const species = useSession((s) => s.config?.species) ?? [];
  const fields = useMemo<Field[]>(() => [
    { name: 'name', label: 'Name' },
    { name: 'tag_no', label: 'Tag number', hint: 'A name or a tag number is needed' },
    { name: 'species_id', label: 'Species', type: 'choice', required: true, options: species.map((s) => ({ id: s.id, label: s.name })) },
    { name: 'sex', label: 'Sex', type: 'choice', options: SEX },
    { name: 'birth_date', label: 'Date of birth', type: 'date' },
    { name: 'age_estimate_months', label: 'Or age in months (estimate)', type: 'number', when: (v) => !v.birth_date },
    ...(animal ? [] : [{ name: 'weight', label: 'Weight (kg)', type: 'number' as const }]),
    { name: 'colour_markings', label: 'Colour and markings' },
    { name: 'notes', label: 'Notes', type: 'multiline' },
  ], [species, animal]);

  return (
    <Screen>
      <Form
        fields={fields}
        initial={animal ? { ...animal, age_estimate_months: '' } : { sex: 'unknown' }}
        submit={animal ? 'Save' : 'Add animal'}
        onSubmit={async (values) => {
          if (animal) {
            if (!values.age_estimate_months) delete values.age_estimate_months;
            await write('PATCH', `/animals/${animal.id}`, { ...values, breed_id: animal.species_id === values.species_id ? animal.breed_id : false }, animal as unknown as Record<string, unknown>);
          } else {
            await write('POST', '/animals', { ...values, client_uuid: Crypto.randomUUID() });
          }
          refreshAll();
          onDone();
        }}
      />
    </Screen>
  );
}

const EVENT_TYPES = [
  { id: 'vaccination', label: 'Vaccination' }, { id: 'deworming', label: 'Deworming' }, { id: 'medication', label: 'Medication' },
  { id: 'disease', label: 'Illness or injury' }, { id: 'weight', label: 'Weight' },
];

/** A health record for an animal or a flock. */
export function EventFormScreen() {
  const nav = useNav();
  const { animalId, unitId, speciesId, event } = useParams<{ animalId?: Id; unitId?: Id; speciesId: Id; event?: HealthEvent }>();
  const products = useApi<Named[]>(`/species/${speciesId}/products`);
  const base = animalId ? `/animals/${animalId}` : `/units/${unitId}`;

  const fields = useMemo<Field[]>(() => {
    const kind = (v: Record<string, unknown>) => String(event?.type ?? v.type);
    const given = (v: Record<string, unknown>) => ['vaccination', 'deworming', 'medication'].includes(kind(v));
    return [
      { name: 'type', label: 'What happened', type: 'choice', required: true, options: EVENT_TYPES },
      { name: 'date', label: 'Date', type: 'date', required: true },
      { name: 'product_id', label: 'KPRL product', type: 'choice', options: (products.data ?? []).map((p) => ({ id: p.id, label: p.name })), when: given },
      { name: 'product', label: 'Or another product', when: (v) => given(v) && !v.product_id },
      { name: 'dose', label: 'Dose', when: given },
      { name: 'weight', label: 'Weight (kg)', type: 'number', when: (v) => kind(v) === 'weight' && !!animalId },
      { name: 'condition', label: 'Condition', when: (v) => kind(v) === 'disease' },
      { name: 'duration_days', label: 'Course length (days)', type: 'number', when: (v) => kind(v) === 'medication' },
      { name: 'next_due_date', label: 'Next one due', type: 'date', when: given },
      { name: 'notes', label: 'Notes', type: 'multiline' },
    ];
  }, [products.data, animalId, event]);

  return (
    <Screen>
      <Form fields={event ? fields.filter((f) => f.name !== 'type') : fields}
        initial={event ? { ...event, product: event.product_name } : { type: 'vaccination', date: isoDay() }}
        submit="Save record"
        onSubmit={async (values) => {
          if (event) await send('PATCH', `/events/${event.id}`, values);
          else await write('POST', `${base}/events`, { ...values, client_uuid: Crypto.randomUUID() });
          refreshAll();
          nav.back();
        }} />
      {event && (
        <Button kind="danger" title="Delete record" onPress={async () => {
          if (!(await ask('Delete this record?'))) return;
          try {
            await send('DELETE', `/events/${event.id}`);
            refreshAll();
            nav.back();
          } catch (error) {
            Alert.alert('Not deleted', (error as Error).message);
          }
        }} />
      )}
    </Screen>
  );
}
