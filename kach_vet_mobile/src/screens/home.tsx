import { View } from 'react-native';

import type { Home } from '../api/types';
import { Button, Card, Empty, Heading, Loaded, Row, Screen, Stagger, T } from '../components/ui';
import { useApi } from '../features/queries';
import { count, day, isoDay } from '../lib/format';
import { useSession } from '../store/session';
import { space } from '../theme';
import { ReminderRow, useNav } from './shared';

export function HomeScreen() {
  const nav = useNav();
  const user = useSession((s) => s.user);
  const query = useApi<Home>('/home');
  const hour = new Date().getHours();
  const hello = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';

  return (
    <Screen onRefresh={() => query.refetch()} refreshing={query.isRefetching}>
      <View>
        <T v="h1">{hello}, {user?.first_name}</T>
        <T v="caption" muted>{day(isoDay())}</T>
      </View>
      <Loaded query={query}>
        {(home) => (
          <>
            {home.banner && (
              <Card tone={home.banner.kind === 'vet_reply' ? 'info' : 'warning'} onPress={() => nav.open(home.banner!.path)}>
                <T v="label">{home.banner.text}</T>
              </Card>
            )}
            <Heading>Due soon</Heading>
            <Card>
              {home.due.items.length ? home.due.items.map((r) => <ReminderRow key={r.id} reminder={r} />) : <T muted>Nothing due in the next 7 days</T>}
              <Button kind="text" title={`All reminders (${home.due.total})`} onPress={() => nav.go('Reminders')} />
            </Card>

            {home.units.length > 0 && <Heading>Flocks</Heading>}
            {home.units.map((u, i) => (
              <Stagger key={u.id} index={i}>
                <Card onPress={() => nav.go('Unit', { id: u.id })}>
                  <T v="h3">{u.name}</T>
                  <T v="caption" muted>{u.farm_name} · {count(u.alive)} alive{u.age_days !== null ? ` · day ${u.age_days}` : ''}</T>
                  {u.can_log && <Button kind={u.logged_today ? 'secondary' : 'primary'} title={u.logged_today ? "Edit today's record" : "Log today's record"} onPress={() => nav.go('DayForm', { id: u.id })} />}
                </Card>
              </Stagger>
            ))}

            {home.pets.length > 0 && (
              <>
                <Heading>My animals</Heading>
                <Card>
                  {home.pets.map((a) => (
                    <Row key={a.id} title={a.name} sub={a.next_due ? `${a.next_due.name} · ${day(a.next_due.date)}` : a.species_name} late={a.next_due?.overdue}
                      photo={a.photo_url} icon="target" onPress={() => nav.go('Animal', { id: a.id })} />
                  ))}
                </Card>
              </>
            )}

            {!home.units.length && !home.pets.length && (
              <Empty text="Add an animal or a farm to start keeping records." action="Add an animal" onAction={() => nav.go('AnimalForm')} />
            )}

            {home.cases.length > 0 && <Heading>Ask a Vet</Heading>}
            {home.cases.map((c) => (
              <Card key={c.id} onPress={() => nav.go('Case', { id: c.id })}>
                <T v="label">{c.subject ?? 'Draft request'}</T>
                <T v="caption" muted>{c.state_label}</T>
              </Card>
            ))}

            {home.spotlight && (
              <>
                <Heading>From KPRL</Heading>
                <Card>
                  <Row title={home.spotlight.name} sub={home.spotlight.used_for} photo={home.spotlight.image_url} icon="shield"
                    onPress={() => nav.go('Product', { id: home.spotlight!.id })} />
                </Card>
              </>
            )}

            {home.learn.items.length > 0 && (
              <View style={{ gap: space[2] }}>
                <Heading>{home.learn.personal ? 'For your animals' : home.learn.species ? `Learn about ${home.learn.species.toLowerCase()}` : 'Learn'}</Heading>
                <Card>
                  {home.learn.items.map((a) => (
                    <Row key={a.id} title={a.name} sub={[a.reason, `${a.reading_minutes} min read`].filter(Boolean).join(' · ')} photo={a.image_url} icon="file" onPress={() => nav.go('Article', { id: a.id })} />
                  ))}
                </Card>
              </View>
            )}
          </>
        )}
      </Loaded>
    </Screen>
  );
}
