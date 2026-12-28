import * as Crypto from 'expo-crypto';
import { useMemo } from 'react';
import { Alert, View } from 'react-native';

import { send } from '../api/client';
import type { Day, Farm, HealthEvent, Id, Named, Page, Stats, Unit } from '../api/types';
import { ask, Field, Form } from '../components/Form';
import { Button, Card, Empty, Heading, Loaded, Row, Screen, Stagger, T } from '../components/ui';
import { refreshAll, useApi } from '../features/queries';
import { count, day, isoDay } from '../lib/format';
import { write } from '../store/outbox';
import { useSession } from '../store/session';
import { space } from '../theme';
import { useNav, useParams } from './shared';

const list = (rows: [string, string][]) => rows.map(([id, label]) => ({ id, label }));
const FARM_TYPES = list([['layers', 'Poultry layers'], ['broilers', 'Poultry broilers'], ['mixed_poultry', 'Mixed poultry'], ['piggery', 'Piggery'],
  ['cattle', 'Cattle ranch'], ['dairy', 'Dairy'], ['ruminants', 'Small ruminants'], ['mixed', 'Mixed']]);
const CAUSES = list([['unknown', 'Unknown'], ['disease', 'Suspected disease'], ['smothering', 'Smothering / crushing'], ['heat', 'Heat stress'],
  ['predator', 'Predator'], ['injury', 'Injury'], ['other', 'Other']]);
const PURPOSES = {
  poultry: list([['broiler', 'Broilers'], ['layer', 'Layers'], ['breeder', 'Breeders'], ['cockerel', 'Cockerels']]),
  other: list([['fattening', 'Fattening'], ['breeding', 'Breeding'], ['dairy', 'Dairy'], ['weaner', 'Weaners'], ['grower', 'Growers'], ['other', 'Other']]),
};
const manages = (role: string) => role === 'owner' || role === 'manager';
const logs = (role: string) => manages(role) || role === 'worker';

export function FarmsScreen() {
  const nav = useNav();
  const query = useApi<Page<Farm>>('/farms?limit=100');
  return (
    <Screen onRefresh={() => query.refetch()} refreshing={query.isRefetching}>
      <Button title="Add a farm" icon="plus" onPress={() => nav.go('FarmForm')} />
      <Button kind="secondary" title="My animals" icon="target" onPress={() => nav.go('Animals')} />
      <Loaded query={query}>
        {(page) => page.items.length ? (
          <>
            {page.items.map((f, i) => (
              <Stagger key={f.id} index={i}>
                <Card onPress={() => nav.go('Farm', { id: f.id })}>
                  <T v="h3">{f.name}</T>
                  <T v="caption" muted>{[f.town, f.state_name].filter(Boolean).join(', ')}</T>
                  <T v="caption">{f.active_units} flocks or groups · {count(f.alive)} animals</T>
                </Card>
              </Stagger>
            ))}
          </>
        ) : <Empty text="No farms yet." />}
      </Loaded>
    </Screen>
  );
}

export function FarmScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const query = useApi<Farm>(`/farms/${id}`);
  return (
    <Screen onRefresh={() => query.refetch()} refreshing={query.isRefetching}>
      <Loaded query={query}>
        {(f) => (
          <>
            <T v="h1">{f.name}</T>
            <T muted>{[f.town, f.lga, f.state_name].filter(Boolean).join(', ')}</T>
            <Card>
              <T v="h3">{count(f.alive)} animals</T>
              <T v="caption" muted>{f.tasks_due ?? 0} tasks due this week{f.mortality_week != null ? ` · ${f.mortality_week}% deaths this week` : ''}</T>
            </Card>
            {manages(f.role) && <Button kind="secondary" title="Edit farm" onPress={() => nav.go('FarmForm', { id: f.id })} />}
            <Button kind="secondary" title="Team" onPress={() => nav.go('Team', { farmId: f.id, manage: manages(f.role) })} />
            {f.role === 'owner' && <Button kind="danger" title="Delete farm" onPress={async () => {
              if (!(await ask('Delete this farm? You can restore it for 30 days from Account.'))) return;
              try {
                await send('DELETE', `/farms/${f.id}`);
                refreshAll();
                nav.back();
              } catch (error) {
                Alert.alert('Not deleted', (error as Error).message);
              }
            }} />}
            {manages(f.role) && <Button title="Add a flock or group" icon="plus" onPress={() => nav.go('UnitForm', { farmId: f.id })} />}
            <Heading>Flocks and groups</Heading>
            {f.units?.length ? f.units.map((u) => (
              <Card key={u.id}>
                <Row title={u.name} sub={`${u.species_name} · ${count(u.alive)} alive${u.status === 'active' ? '' : ' · closed'}`} icon="grid" onPress={() => nav.go('Unit', { id: u.id })} />
              </Card>
            )) : <T muted>No flocks yet.</T>}
          </>
        )}
      </Loaded>
    </Screen>
  );
}

export function FarmFormScreen() {
  const nav = useNav();
  const { id } = useParams<{ id?: Id }>();
  const current = useApi<Farm & { address: string | null }>(`/farms/${id}`, !!id);
  const states = useApi<Named[]>('/states');
  const fields = useMemo<Field[]>(() => [
    { name: 'name', label: 'Farm name', required: true },
    { name: 'farm_type', label: 'Farm type', type: 'choice', required: true, options: FARM_TYPES },
    { name: 'state_id', label: 'State', type: 'choice', required: true, options: (states.data ?? []).map((s) => ({ id: s.id, label: s.name })) },
    { name: 'lga', label: 'LGA', required: true },
    { name: 'town', label: 'Town' },
    { name: 'address', label: 'Address', type: 'multiline' },
  ], [states.data]);
  if (id && !current.data) return <Screen><Loaded query={current}>{() => null}</Loaded></Screen>;
  return (
    <Screen>
      <Form fields={fields} initial={current.data} submit={id ? 'Save' : 'Add farm'} onSubmit={async (values) => {
        const farm = id
          ? await send<Farm>('PATCH', `/farms/${id}`, values)
          : await send<Farm>('POST', '/farms', { ...values, client_uuid: Crypto.randomUUID() });
        refreshAll();
        if (id) nav.back();
        else nav.replace('Farm', { id: farm.id });
      }} />
    </Screen>
  );
}

export function UnitFormScreen() {
  const nav = useNav();
  const { farmId, unit } = useParams<{ farmId?: Id; unit?: Unit }>();
  const species = useSession((s) => s.config?.species) ?? [];
  const fields = useMemo<Field[]>(() => {
    const poultry = (id: unknown) => species.find((s) => s.id === id)?.kind === 'poultry';
    return [
      { name: 'name', label: 'Name', required: true, hint: 'Like House 1, March batch' },
      { name: 'species_id', label: 'Species', type: 'choice', required: true, options: species.map((s) => ({ id: s.id, label: s.name })) },
      { name: 'purpose', label: 'Purpose', type: 'choice', options: PURPOSES.poultry, when: (v) => poultry(v.species_id) },
      { name: 'purpose', label: 'Purpose', type: 'choice', options: PURPOSES.other, when: (v) => !!v.species_id && !poultry(v.species_id) },
      // what arrived is set once; later changes go through daily records
      ...(unit ? [] : ([
        { name: 'initial_count', label: 'Number placed', type: 'number', required: true },
        { name: 'start_date', label: 'Arrival date', type: 'date', required: true },
        { name: 'age_at_start_days', label: 'Age on arrival (days)', type: 'number' },
      ] as Field[])),
      { name: 'house_label', label: 'House or pen' },
    ];
  }, [species, unit]);
  return (
    <Screen>
      <Form fields={fields} initial={unit ?? { start_date: isoDay(), age_at_start_days: 1 }} submit={unit ? 'Save' : 'Add'} onSubmit={async (values) => {
        if (unit) await send('PATCH', `/units/${unit.id}`, values);
        else await send('POST', `/farms/${farmId}/units`, { ...values, client_uuid: Crypto.randomUUID() });
        refreshAll();
        nav.back();
      }} />
    </Screen>
  );
}

export function UnitScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const unit = useApi<Unit>(`/units/${id}`);
  const stats = useApi<Stats>(`/units/${id}/stats?days=30`);
  const days = useApi<Page<Day>>(`/units/${id}/records`);
  const events = useApi<Page<HealthEvent>>(`/units/${id}/events`);
  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={unit}>
        {(u) => (
          <>
            <T v="h1">{u.name}</T>
            <T muted>{[u.farm_name, u.species_name, u.age_days !== null ? `day ${u.age_days}` : null].filter(Boolean).join(' · ')}</T>
            <Card>
              <T v="display">{count(u.alive)}</T>
              <T v="caption" muted>alive · {u.mortality_rate}% mortality so far</T>
              {stats.data && (
                <T v="caption">
                  {[`${stats.data.mortality_week} deaths in 7 days`, stats.data.avg_weight_g ? `${stats.data.avg_weight_g} g average` : null,
                    stats.data.fcr ? `FCR ${stats.data.fcr}` : null, stats.data.laying_week ? `${stats.data.laying_week}% laying` : null].filter(Boolean).join(' · ')}
                </T>
              )}
            </Card>
            {logs(u.role) && u.status === 'active' && (
              <View style={{ gap: space[2] }}>
                <Button title="Log today's record" icon="plus" onPress={() => nav.go('DayForm', { id: u.id })} />
                <Button kind="secondary" title="Add health record" onPress={() => nav.go('EventForm', { unitId: u.id, speciesId: u.species_id })} />
                {manages(u.role) && (
                  <>
                    <Button kind="secondary" title="Vaccination programme" onPress={() => nav.go('Programme', { unit: u })} />
                    <Button kind="secondary" title="Edit flock" onPress={() => nav.go('UnitForm', { unit: u })} />
                    <Button kind="danger" title="Close flock" onPress={() => nav.go('CloseUnit', { id: u.id })} />
                  </>
                )}
              </View>
            )}
            <Heading>Daily records</Heading>
            <Loaded query={days} rows={2}>
              {(page) => page.items.length ? (
                <Card>
                  {page.items.map((d) => (
                    <Row key={d.id} title={day(d.date)} icon="calendar"
                      sub={[`${d.mortality} dead`, d.feed_kg ? `${d.feed_kg} kg feed` : null, d.eggs_collected ? `${count(d.eggs_collected)} eggs` : null, d.waiting ? 'waiting to be sent' : null].filter(Boolean).join(' · ')} />
                  ))}
                </Card>
              ) : <T muted>No daily records yet.</T>}
            </Loaded>
            <Heading>Health history</Heading>
            <Loaded query={events} rows={1}>
              {(page) => page.items.length ? (
                <Card>
                  {page.items.map((e) => <Row key={e.id} title={[e.type_label, e.product_name].filter(Boolean).join(' · ')} sub={day(e.date)} icon="shield" />)}
                </Card>
              ) : <T muted>No health records yet.</T>}
            </Loaded>
          </>
        )}
      </Loaded>
    </Screen>
  );
}

export function DayFormScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const unit = useApi<Unit>(`/units/${id}`);
  const today = isoDay();
  const existing = useApi<Day | null>(`/units/${id}/records?date=${today}`);
  const fields = useMemo<Field[]>(() => {
    const layer = unit.data?.purpose === 'layer';
    const number = (name: string, label: string): Field => ({ name, label, type: 'number' });
    return [
      number('mortality', 'Deaths'),
      { name: 'mortality_cause', label: 'Cause', type: 'choice', options: CAUSES, when: (v) => Number(v.mortality) > 0 },
      number('culls', 'Culls'),
      number('sold', 'Sold'),
      number('added', 'Added'),
      number('feed_kg', 'Feed (kg)'),
      number('water_litres', 'Water (litres)'),
      ...(layer ? [number('eggs_collected', 'Eggs collected'), number('eggs_cracked', 'Cracked eggs')] : []),
      number('avg_weight_g', 'Average weight (g)'),
      number('weighed_count', 'Number weighed'),
      { name: 'notes', label: 'Notes', type: 'multiline' },
    ];
  }, [unit.data?.purpose]);

  if (!unit.data || existing.data === undefined) return <Screen><Loaded query={existing}>{() => null}</Loaded></Screen>;
  // zeros start empty so a tap types the number straight in
  const initial = Object.fromEntries(Object.entries(existing.data ?? {}).map(([k, v]) => [k, v === 0 ? '' : v]));
  return (
    <Screen>
      <T muted>{unit.data.name} · {day(today)}</T>
      <Form fields={fields} initial={initial} submit="Save record" onSubmit={async (values) => {
        await write('POST', `/units/${id}/records`, { ...values, date: today }, existing.data as unknown as Record<string, unknown> | null);
        refreshAll();
        nav.back();
      }} />
    </Screen>
  );
}
