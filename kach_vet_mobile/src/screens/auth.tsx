import { useState } from 'react';
import { Linking, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { deviceInfo, send } from '../api/client';
import type { SignedIn } from '../api/types';
import { Field, Form } from '../components/Form';
import { Button, Chips, Screen, Sheet, T } from '../components/ui';
import { useSession } from '../store/session';
import { space, useColors } from '../theme';

const enter = async (result: SignedIn) => useSession.getState().signIn(result.access_token, result.user);

const PASSWORD: Field[] = [
  { name: 'email', label: 'Email', type: 'email', required: true },
  { name: 'password', label: 'Password', type: 'password', required: true },
];
const PHONE: Field[] = [{ name: 'phone', label: 'Phone number', type: 'phone', required: true, hint: 'Like 0803 123 4567' }];
const CODE: Field[] = [{ name: 'code', label: 'Code from the text message', type: 'number', required: true }];
const SIGNUP: Field[] = [
  { name: 'first_name', label: 'First name', required: true },
  { name: 'last_name', label: 'Last name', required: true },
  { name: 'email', label: 'Email', type: 'email', required: true },
  { name: 'phone', label: 'Phone number', type: 'phone', required: true },
  { name: 'password', label: 'Password', type: 'password', required: true, hint: 'At least 8 characters' },
  { name: 'accept_terms', label: 'I accept the Terms of Use and Privacy Policy', type: 'switch' },
  { name: 'accept_marketing', label: 'Send me news and offers', type: 'switch' },
];

export function AuthScreen() {
  const insets = useSafeAreaInsets();
  const colors = useColors();
  const config = useSession((s) => s.config);
  const server = useSession((s) => s.server);
  const [mode, setMode] = useState<'password' | 'code' | 'signup'>('password');
  const [phone, setPhone] = useState('');
  const [editServer, setEditServer] = useState(false);

  return (
    <Screen>
      <View style={{ paddingTop: insets.top + space[8], gap: space[1] }}>
        <T v="display" color={colors.primary}>KachCare</T>
        <T muted>Care for your pets and your farm.</T>
      </View>
      <Chips
        value={mode}
        onChange={(m) => { setMode(m); setPhone(''); }}
        options={[{ id: 'password', label: 'Sign in' }, { id: 'code', label: 'Use a text code' }, { id: 'signup', label: 'Create account' }]}
      />

      {mode === 'password' && (
        <Form key="password" fields={PASSWORD} submit="Sign in" onSubmit={async (v) => enter(await send<SignedIn>('POST', '/auth/login', { ...v, device: deviceInfo() }))} />
      )}

      {mode === 'code' && !phone && (
        <Form key="phone" fields={PHONE} submit="Send code" onSubmit={async (v) => {
          const sent = await send<{ phone: string }>('POST', '/auth/otp/request', v);
          setPhone(sent.phone);
        }} />
      )}
      {mode === 'code' && !!phone && (
        <>
          <T>If {phone} is registered, a 6-digit code is on its way.</T>
          <CodeForm phone={phone} />
          <Button kind="text" title="Change number" onPress={() => setPhone('')} />
        </>
      )}

      {mode === 'signup' && (
        <Form key="signup" fields={SIGNUP} submit="Create account" onSubmit={async (v) => enter(await send<SignedIn>('POST', '/auth/signup', { ...v, device: deviceInfo() }))}>
          {!!config?.terms_url && <Button kind="text" title="Read the Terms of Use" onPress={() => Linking.openURL(config.terms_url!)} />}
          {!!config?.privacy_url && <Button kind="text" title="Read the Privacy Policy" onPress={() => Linking.openURL(config.privacy_url!)} />}
        </Form>
      )}

      {__DEV__ && <Button kind="text" title={`Server: ${server || 'not set'}`} onPress={() => setEditServer(true)} />}
      <Sheet open={editServer} title="Server address" onClose={() => setEditServer(false)}>
        <Form fields={[{ name: 'server', label: 'Address', type: 'email', required: true, hint: 'Like http://192.168.1.20:8069' }]} initial={{ server }} submit="Save"
          onSubmit={async (v) => { useSession.getState().setServer(v.server); setEditServer(false); }} />
      </Sheet>
    </Screen>
  );
}

function CodeForm({ phone }: { phone: string }) {
  const colors = useColors();
  const [wrong, setWrong] = useState('');
  return (
    <Form fields={CODE} submit="Sign in" onSubmit={async (v) => {
      setWrong('');
      const result = await send<SignedIn>('POST', '/auth/otp/verify', { phone, code: String(v.code), device: deviceInfo() });
      if (!result.ok) return setWrong(result.message ?? "That code isn't right.");
      await enter(result);
    }}>
      {!!wrong && <T color={colors.danger}>{wrong}</T>}
    </Form>
  );
}

/** Shown after a new version of the Terms or Privacy Policy. */
export function ConsentScreen() {
  const insets = useSafeAreaInsets();
  const config = useSession((s) => s.config);
  const [busy, setBusy] = useState(false);
  return (
    <Screen>
      <View style={{ paddingTop: insets.top + space[8], gap: space[3] }}>
        <T v="h1">Our terms have changed</T>
        <T muted>Please accept the new Terms of Use and Privacy Policy to carry on.</T>
      </View>
      {!!config?.terms_url && <Button kind="text" title="Terms of Use" onPress={() => Linking.openURL(config.terms_url!)} />}
      {!!config?.privacy_url && <Button kind="text" title="Privacy Policy" onPress={() => Linking.openURL(config.privacy_url!)} />}
      <Button title="I accept" busy={busy} onPress={async () => {
        setBusy(true);
        try {
          await send('POST', '/me/consents', { accept_policy: true });
          const { user, setUser } = useSession.getState();
          if (user) setUser({ ...user, needs_consent: false });
        } finally {
          setBusy(false);
        }
      }} />
      <Button kind="text" title="Sign out" onPress={() => useSession.getState().clear()} />
    </Screen>
  );
}

export function UpdateScreen() {
  return (
    <Screen>
      <View style={{ paddingTop: 120, alignItems: 'center', gap: space[3] }}>
        <T v="h1">Update KachCare</T>
        <T muted style={{ textAlign: 'center' }}>This version is too old to keep your records safe. Update it from your app store to continue.</T>
      </View>
    </Screen>
  );
}
