import * as SecureStore from 'expo-secure-store';
import { create } from 'zustand';

import type { Config, User } from '../api/types';
import { defaultServer } from '../config';
import { load, remove, save } from './storage';

const TOKEN = 'kach_vet_token';

export type Theme = 'system' | 'light' | 'dark';

type Session = {
  ready: boolean;
  server: string;
  token: string | null;
  user: User | null;
  config: Config | null;
  dataSaver: boolean;
  theme: Theme;
  restore: () => Promise<void>;
  signIn: (token: string, user: User) => Promise<void>;
  setUser: (user: User) => void;
  setConfig: (config: Config) => void;
  setServer: (server: string) => void;
  setDataSaver: (on: boolean) => void;
  setTheme: (theme: Theme) => void;
  /** The server stopped accepting the token: sign out but keep unsent changes for the same person. */
  expire: () => Promise<void>;
  /** Sign out and remove everything of this person's from the phone. */
  clear: () => Promise<void>;
};

export const useSession = create<Session>((set) => ({
  ready: false,
  server: defaultServer(),
  token: null,
  user: null,
  config: null,
  dataSaver: false,
  theme: 'dark',
  restore: async () => {
    const [token, user, config, server, dataSaver, theme] = await Promise.all([
      SecureStore.getItemAsync(TOKEN),
      load<User | null>('user', null),
      load<Config | null>('config', null),
      load('server', ''),
      load('data_saver', false),
      load<Theme>('theme', 'dark'),
    ]);
    set({ token, user: token ? user : null, config, dataSaver, theme, server: server || defaultServer() });
  },
  signIn: async (token, user) => {
    // nothing of one person's is shown to, or sent as, the next
    if ((await load<number>('owner', user.id)) !== user.id) await Promise.all([remove('answer_'), remove('outbox')]);
    await SecureStore.setItemAsync(TOKEN, token);
    await Promise.all([save('owner', user.id), save('user', user)]);
    set({ token, user });
  },
  setUser: (user) => {
    save('user', user);
    set({ user });
  },
  setConfig: (config) => {
    save('config', config);
    set({ config });
  },
  setServer: (value) => {
    const server = value.trim().replace(/\/+$/, '');
    save('server', server);
    set({ server });
  },
  setDataSaver: (on) => {
    save('data_saver', on);
    set({ dataSaver: on });
  },
  setTheme: (theme) => {
    save('theme', theme);
    set({ theme });
  },
  expire: async () => {
    set({ token: null, user: null });
    await SecureStore.deleteItemAsync(TOKEN);
  },
  clear: async () => {
    set({ token: null, user: null });
    await SecureStore.deleteItemAsync(TOKEN);
    await Promise.all([remove('answer_'), remove('outbox'), remove('user')]);
  },
}));
