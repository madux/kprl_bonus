/** Account, privacy, devices, and the changes waiting to be sent. */
import { useMemo, useState } from 'react';
import { Alert, Linking, Switch, View } from 'react-native';

import { send } from '../api/client';
import type { Deleted, Device, Named, Preferences, Profile } from '../api/types';
import { ask, Field, Form } from '../components/Form';
import { Button, Card, Chips, Empty, Heading, Loaded, Photo, Row, Screen, Sheet, T } from '../components/ui';
import { pickPhoto } from '../features/media';
import { clearReminders } from '../features/notifications';
import { refreshAll, useApi } from '../features/queries';
import { day } from '../lib/format';
import { resolve, useOutbox } from '../store/outbox';
import { ruleFor } from '../store/rules';
import { type Theme, useSession } from '../store/session';
import { space, useColors } from '../theme';
import { useNav } from './shared';

const THEMES: { id: Theme; label: string }[] = [{ id: 'system', label: 'System' }, { id: 'light', label: 'Light' }, { id: 'dark', label: 'Dark' }];
const failed = (error: unknown) => Alert.alert('Not saved', (error as Error).message);

export async function signOut() {
  if (useOutbox.getState().items.length && !(await ask('Some changes have not been sent yet and will be lost. Sign out anyway?'))) return;
  await send('POST', '/auth/logout').catch(() => undefined);
  await clearReminders();
  useOutbox.setState({ items: [] });
  await useSession.getState().clear();
}

function Toggle({ label, value, onChange }: { label: string; value: boolean; onChange: (on: boolean) => void }) {
  const colors = useColors();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: space[3], minHeight: 48 }}>
      <View style={{ flex: 1 }}><T>{label}</T></View>
      <Switch value={value} onValueChange={onChange} trackColor={{ true: colors.primary }} accessibilityLabel={label} />
    </View>
  );
}

const TOPICS: [string, string][] = [['reminder', 'Reminders'], ['case', 'Vet replies'], ['content', 'New articles'], ['product', 'Products']];
const CHANNELS: [string, string][] = [['push', 'app'], ['sms', 'SMS'], ['email', 'email']];

export function AccountScreen() {
  const nav = useNav();
  const config = useSession((s) => s.config);
  const dataSaver = useSession((s) => s.dataSaver);
  const theme = useSession((s) => s.theme);
  const pro = useSession((s) => !!s.user?.pro);
  const distributor = useSession((s) => !!s.user?.distributor);
  const waiting = useOutbox((s) => s.items.length);
  const profile = useApi<Profile>('/me/profile');
  const preferences = useApi<Preferences>('/me/preferences');
  const devices = useApi<Device[]>('/me/sessions');
  const deleted = useApi<Deleted[]>('/me/deleted');
  const [sheet, setSheet] = useState<'profile' | 'phone' | 'delete' | null>(null);

  const call = async (method: 'POST' | 'PATCH' | 'DELETE', path: string, body?: object) => {
    try {
      await send(method, path, body);
      refreshAll();
    } catch (error) {
      failed(error);
    }
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={profile} rows={2}>
        {(p) => (
          <>
            <Card style={{ alignItems: 'center' }}>
              <Photo path={p.photo_url} size={96} />
              <T v="h2">{p.first_name} {p.last_name}</T>
              <T muted>{p.phone}</T>
              <T muted>{p.email}</T>
            </Card>
            {distributor && <Button title="Distributor orders" icon="layers" onPress={() => nav.go('DistributorOrders')} />}
            {pro && <Button title="Pro mode" icon="grid" onPress={() => nav.go('Pro')} />}
            {!!p.email && !p.email_verified && <Button kind="secondary" title="Confirm your email" onPress={async () => {
              await call('POST', '/me/email/verification');
              Alert.alert('Check your email', 'We sent you a link.');
            }} />}
            <Button kind="secondary" title="Edit profile" onPress={() => setSheet('profile')} />
            <Button kind="secondary" title="Change phone number" onPress={() => setSheet('phone')} />
            <PhoneSheet open={sheet === 'phone'} onClose={() => setSheet(null)} />
            <Button kind="secondary" title="Change photo" onPress={async () => {
              const image = await pickPhoto();
              if (image) await call('POST', '/me/avatar', { image });
            }} />
            <ProfileSheet profile={p} open={sheet === 'profile'} onClose={() => setSheet(null)} />
          </>
        )}
      </Loaded>

      <Card>
        <Row title="Changes waiting to be sent" sub={waiting ? `${waiting} on this phone` : 'Everything is sent'} icon="cloud" onPress={() => nav.go('Sync')} />
        <Row title="Orders" icon="bag" onPress={() => nav.go('Orders')} />
        <Row title="Appointments" icon="calendar" onPress={() => nav.go('Appointments')} />
        <Row title="Reminders" icon="clock" onPress={() => nav.go('Reminders')} />
        <Row title="My animals" icon="target" onPress={() => nav.go('Animals')} />
        <Row title="My farm" icon="building" onPress={() => nav.go('Farms')} />
        <Row title="Learn" icon="file" onPress={() => nav.go('Learn')} />
      </Card>

      <Heading>This phone</Heading>
      <Card>
        <Toggle label="Data saver (no pictures)" value={dataSaver} onChange={useSession.getState().setDataSaver} />
        <T v="label">Theme</T>
        <Chips options={THEMES} value={theme} onChange={useSession.getState().setTheme} />
      </Card>

      <Heading>Notifications</Heading>
      <Loaded query={preferences} rows={2}>
        {(prefs) => (
          <>
            {TOPICS.map(([topic, label]) => (
              <Card key={topic}>
                <T v="label">{label}</T>
                {CHANNELS.map(([channel, name]) => (
                  <Toggle key={channel} label={`By ${name}`} value={!!prefs.notifications[topic]?.[channel]}
                    onChange={(on) => call('PATCH', '/me/preferences', { notifications: { [topic]: { [channel]: on } } })} />
                ))}
                {topic === 'reminder' && (
                  <>
                    <Toggle label="When daily records are missing" value={prefs.extras.missing_record}
                      onChange={(on) => call('PATCH', '/me/preferences', { extras: { missing_record: on } })} />
                    <Toggle label="Advice when a season starts" value={prefs.extras.season_advice}
                      onChange={(on) => call('PATCH', '/me/preferences', { extras: { season_advice: on } })} />
                  </>
                )}
              </Card>
            ))}
            <Heading>Privacy</Heading>
            <Card>
              <Toggle label="News and offers" value={prefs.consents.marketing} onChange={(granted) => call('POST', '/me/consents', { type: 'marketing', granted })} />
              <Toggle label="Help improve the app with usage data" value={prefs.consents.analytics} onChange={(granted) => call('POST', '/me/consents', { type: 'analytics', granted })} />
              <Button kind="text" title="Get a copy of my data" onPress={async () => {
                await call('POST', '/me/export');
                Alert.alert('Requested', 'We are preparing your data. Download it from the KachCare website.');
              }} />
              {!!config?.terms_url && <Button kind="text" title="Terms of Use" onPress={() => Linking.openURL(config.terms_url!)} />}
              {!!config?.privacy_url && <Button kind="text" title="Privacy Policy" onPress={() => Linking.openURL(config.privacy_url!)} />}
            </Card>
          </>
        )}
      </Loaded>

      <Heading>Signed-in devices</Heading>
      <Loaded query={devices} rows={1}>
        {(rows) => (
          <Card>
            {rows.map((d) => (
              <Row key={d.id} title={d.name} sub={d.current ? 'This phone' : `Last used ${day(d.last_seen)}`} icon="grid"
                right={d.current ? <View /> : <Button kind="text" title="Sign out" onPress={() => call('DELETE', `/me/sessions/${d.id}`)} />} />
            ))}
          </Card>
        )}
      </Loaded>

      {!!deleted.data?.length && (
        <>
          <Heading>Recently deleted</Heading>
          <Card>
            {deleted.data.map((d) => (
              <Row key={`${d.kind}${d.id}`} title={d.name} sub={`Kept until ${day(d.until)}`} icon="repeat"
                right={<Button kind="text" title="Restore" onPress={() => call('POST', `/${d.kind}s/${d.id}/restore`)} />} />
            ))}
          </Card>
        </>
      )}

      <Button kind="secondary" title="Sign out" onPress={signOut} />
      <Button kind="danger" title="Delete my account" onPress={() => setSheet('delete')} />
      <DeleteSheet open={sheet === 'delete'} onClose={() => setSheet(null)} />
    </Screen>
  );
}

function ProfileSheet({ profile, open, onClose }: { profile: Profile; open: boolean; onClose: () => void }) {
  const states = useApi<Named[]>('/states', open);
  const fields = useMemo<Field[]>(() => [
    { name: 'first_name', label: 'First name', required: true },
    { name: 'last_name', label: 'Last name', required: true },
    { name: 'state_id', label: 'State', type: 'choice', options: (states.data ?? []).map((s) => ({ id: s.id, label: s.name })) },
    { name: 'lga', label: 'LGA' },
  ], [states.data]);
  return (
    <Sheet open={open} title="Edit profile" onClose={onClose}>
      <Form fields={fields} initial={profile} submit="Save" onSubmit={async (values) => {
        await send('PATCH', '/me/profile', values);
        refreshAll();
        onClose();
      }} />
    </Sheet>
  );
}

/** Codes go to the old and the new number; both are needed. */
function PhoneSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const colors = useColors();
  const [step, setStep] = useState<{ phone: string; old: boolean } | null>(null);
  const [wrong, setWrong] = useState('');
  return (
    <Sheet open={open} title="Change phone number" onClose={onClose}>
      {!step ? (
        <Form key="number" fields={[{ name: 'phone', label: 'New phone number', type: 'phone', required: true }]} submit="Send codes"
          onSubmit={async (v) => {
            const result = await send<{ sent_to_old: boolean }>('POST', '/me/phone', v);
            setStep({ phone: String(v.phone), old: result.sent_to_old });
          }} />
      ) : (
        <Form key="codes" submit="Change number"
          fields={[
            ...(step.old ? [{ name: 'old_code', label: 'Code sent to your old number', type: 'number' as const, required: true }] : []),
            { name: 'code', label: 'Code sent to your new number', type: 'number', required: true },
          ]}
          onSubmit={async (v) => {
            const result = await send<{ ok: boolean; message?: string }>('POST', '/me/phone', {
              phone: step.phone, code: String(v.code), old_code: String(v.old_code ?? ''),
            });
            if (!result.ok) return setWrong(result.message ?? "That code isn't right.");
            setStep(null);
            refreshAll();
            onClose();
          }}>
          {!!wrong && <T color={colors.danger}>{wrong}</T>}
        </Form>
      )}
    </Sheet>
  );
}

function DeleteSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const colors = useColors();
  const [sent, setSent] = useState(false);
  const [wrong, setWrong] = useState('');
  return (
    <Sheet open={open} title="Delete my account" onClose={onClose}>
      <T>Your account is deleted after 30 days. Signing in again before then cancels it.</T>
      {!sent ? (
        <Button kind="danger" title="Send me a code" onPress={async () => {
          try {
            await send('POST', '/me/delete-request', {});
            setSent(true);
          } catch (error) {
            failed(error);
          }
        }} />
      ) : (
        <Form fields={[{ name: 'code', label: 'Code from the text message', type: 'number', required: true }]} submit="Delete my account"
          onSubmit={async (v) => {
            const result = await send<{ ok: boolean; message?: string }>('POST', '/me/delete-request', { code: String(v.code) });
            if (!result.ok) return setWrong(result.message ?? "That code isn't right.");
            await clearReminders();
            await useSession.getState().clear();
          }}>
          {!!wrong && <T color={colors.danger}>{wrong}</T>}
        </Form>
      )}
    </Sheet>
  );
}

export function SyncScreen() {
  const items = useOutbox((s) => s.items);
  return (
    <Screen>
      {!items.length && <Empty text="Everything has been sent." />}
      {items.map((item) => (
        <Card key={item.id} tone={item.status === 'waiting' ? undefined : 'warning'}>
          <T v="label">{ruleFor(item.method, item.path)?.label(item.body)}</T>
          <T v="caption" muted>{item.status === 'waiting' ? 'Waiting for a connection' : item.message}</T>
          {(item.status === 'clash' || item.status === 'confirm') && (
            <Button title={item.status === 'clash' ? 'Keep mine' : 'Save anyway'} onPress={() => resolve(item.id, true)} />
          )}
          <Button kind="secondary" title={item.status === 'clash' ? 'Keep saved' : 'Discard'} onPress={async () => {
            if (await ask('Discard this change?')) await resolve(item.id, false);
          }} />
        </Card>
      ))}
    </Screen>
  );
}
