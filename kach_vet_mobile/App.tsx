import { WorkSans_400Regular } from '@expo-google-fonts/work-sans/400Regular';
import { WorkSans_500Medium } from '@expo-google-fonts/work-sans/500Medium';
import { WorkSans_600SemiBold } from '@expo-google-fonts/work-sans/600SemiBold';
import { WorkSans_700Bold } from '@expo-google-fonts/work-sans/700Bold';
import NetInfo from '@react-native-community/netinfo';
import { QueryClientProvider } from '@tanstack/react-query';
import { useFonts } from 'expo-font';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { Appearance, AppState, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { send } from './src/api/client';
import type { Config, User } from './src/api/types';
import { T } from './src/components/ui';
import { APP_VERSION } from './src/config';
import { onReminderTap, scheduleReminders } from './src/features/notifications';
import { queryClient, refreshAll } from './src/features/queries';
import { olderThan } from './src/lib/format';
import { Navigation } from './src/navigation';
import { AuthScreen, ConsentScreen, UpdateScreen } from './src/screens/auth';
import { flush, restoreOutbox, useOutbox } from './src/store/outbox';
import { type Theme, useSession } from './src/store/session';
import { useColors } from './src/theme';

/** The chosen theme applies to the whole app, the phone's own date pickers and dialogs included. */
const applyTheme = (theme: Theme) => Appearance.setColorScheme(theme === 'system' ? 'auto' : theme);
applyTheme(useSession.getState().theme);
useSession.subscribe((now, before) => {
  if (now.theme !== before.theme) applyTheme(now.theme);
});

/** S0: read what is on the phone, then ask the server for its settings (3 s, else keep the saved ones). */
async function start() {
  await useSession.getState().restore();
  await restoreOutbox();
  try {
    useSession.getState().setConfig(await send<Config>('GET', '/config', undefined, { timeout: 3000 }));
  } catch {
    // offline start: the saved settings stand
  }
  useSession.setState({ ready: true });
}

async function syncNow() {
  const before = useOutbox.getState().sent;
  await flush();
  if (useOutbox.getState().sent !== before) refreshAll();
  await scheduleReminders();
}

export default function App() {
  const colors = useColors();
  const [fonts, fontError] = useFonts({ WorkSans_400Regular, WorkSans_500Medium, WorkSans_600SemiBold, WorkSans_700Bold });
  const { ready, token, user, config, server } = useSession();

  useEffect(() => {
    start();
  }, []);

  // a new server address (development): read its settings
  useEffect(() => {
    if (ready) send<Config>('GET', '/config').then(useSession.getState().setConfig, () => undefined);
  }, [ready, server]);

  // signed in: refresh the profile, send what waited, and do it again when the phone reconnects
  useEffect(() => {
    if (!token) {
      queryClient.clear();
      return;
    }
    send<{ user: User | null }>('GET', '/me').then((me) => me.user && useSession.getState().setUser(me.user), () => undefined);
    restoreOutbox().then(syncNow);
    const taps = onReminderTap();
    const net = NetInfo.addEventListener((state) => {
      if (state.isConnected) syncNow();
    });
    const app = AppState.addEventListener('change', (state) => {
      if (state === 'active') syncNow();
    });
    return () => {
      net();
      app.remove();
      taps();
    };
  }, [token]);

  if (!ready || (!fonts && !fontError)) {
    return (
      <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.bg }}>
        <T v="h1" color={colors.primary}>KachCare</T>
      </View>
    );
  }

  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <QueryClientProvider client={queryClient}>
          <StatusBar style="auto" />
          {config && olderThan(APP_VERSION, config.min_app_version) ? <UpdateScreen />
            : !token || !user ? <AuthScreen />
              : user.needs_consent ? <ConsentScreen /> : <Navigation />}
        </QueryClientProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
