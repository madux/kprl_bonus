import { useNavigation, useRoute } from '@react-navigation/native';
import { Pressable, View } from 'react-native';

import { ApiError } from '../api/client';
import type { Reminder } from '../api/types';
import { ask } from '../components/Form';
import { Icon, IconName, Row } from '../components/ui';
import { refreshAll } from '../features/queries';
import { dueLabel } from '../lib/format';
import { target } from '../navigation/paths';
import { write } from '../store/outbox';
import type { Body } from '../store/rules';
import { useColors } from '../theme';

/** Screens are few and take plain params; typed loosely in one place. */
export function useNav() {
  const navigation = useNavigation<any>();
  return {
    go: (name: string, params?: object) => navigation.navigate(name, params),
    back: () => navigation.goBack(),
    replace: (name: string, params?: object) => navigation.replace(name, params),
    open: (path: string | null | undefined) => {
      const found = target(path);
      if (found) navigation.navigate(found.name, found.params);
    },
  };
}

export const useParams = <P,>() => (useRoute().params ?? {}) as P;

/** Send a change, asking first when the server wants a confirmation. True when it was saved or queued. */
export async function change(method: 'POST' | 'PATCH', path: string, body: Body): Promise<boolean> {
  try {
    await write(method, path, body);
  } catch (error) {
    if (!(error instanceof ApiError) || error.code !== 'confirm_required' || !(await ask(error.message))) throw error;
    await write(method, path, { ...body, confirm: true });
  }
  refreshAll();
  return true;
}

export const REMINDER_ICONS: Record<string, IconName> = {
  vaccination: 'shield', deworming: 'repeat', medication: 'plus', follow_up: 'send',
  appointment: 'calendar', weighing: 'scale', care: 'check', other: 'clock',
};

export function ReminderRow({ reminder }: { reminder: Reminder }) {
  const nav = useNav();
  const colors = useColors();
  const open = !['done', 'skipped', 'cancelled'].includes(reminder.state);
  return (
    <View>
      <Row
        title={reminder.name}
        sub={[reminder.subject, dueLabel(reminder.date), reminder.time].filter(Boolean).join(' · ')}
        late={reminder.overdue}
        icon={REMINDER_ICONS[reminder.type] ?? 'clock'}
        onPress={() => nav.go('Reminder', { id: reminder.id })}
        right={open ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`Mark done: ${reminder.name}`}
            style={{ width: 48, height: 48, alignItems: 'center', justifyContent: 'center' }}
            onPress={() => change('POST', `/reminders/${reminder.id}/done`, { save_history: reminder.can_save_history }).catch(() => refreshAll())}
          >
            <Icon name="check" color={colors.primary} />
          </Pressable>
        ) : undefined}
      />
    </View>
  );
}
