/** Reminders for the next 30 days are set on the phone, so they ring without a connection. */
import * as Linking from 'expo-linking';

import type { Reminder, ReminderPage } from '../api/types';
import { read } from '../store/outbox';

const DAYS = 30;
const MOST = 60; // iOS keeps at most 64 pending

export function upcoming(items: Reminder[], now = new Date()) {
  const until = now.getTime() + DAYS * 86400000;
  return items
    .map((r) => ({ reminder: r, at: new Date(`${r.date}T${r.time}:00`) }))
    .filter(({ at }) => at.getTime() > now.getTime() && at.getTime() <= until)
    .sort((a, b) => a.at.getTime() - b.at.getTime())
    .slice(0, MOST);
}

export async function scheduleReminders(): Promise<void> {
  try {
    // loaded here: Expo Go limits this module, and the app must still run without it
    const Notifications = require('expo-notifications') as typeof import('expo-notifications');
    let permission = await Notifications.getPermissionsAsync();
    if (!permission.granted && permission.canAskAgain) permission = await Notifications.requestPermissionsAsync();
    if (!permission.granted) return;
    await Notifications.setNotificationChannelAsync('kach_vet_reminders', { name: 'Reminders', importance: Notifications.AndroidImportance.HIGH });
    const page = await read<ReminderPage>('/reminders?tab=upcoming&limit=100');
    await Notifications.cancelAllScheduledNotificationsAsync();
    for (const { reminder, at } of upcoming(page.items)) {
      await Notifications.scheduleNotificationAsync({
        content: { title: reminder.name, body: reminder.subject ?? 'KachCare reminder', data: { reminder_id: reminder.id } },
        trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: at, channelId: 'kach_vet_reminders' },
      });
    }
  } catch {
    // no notifications in this build or no saved reminders yet; the in-app list is unaffected
  }
}

/** Tapping a reminder's notification opens it. Returns the way to stop listening. */
export function onReminderTap(): () => void {
  try {
    const Notifications = require('expo-notifications') as typeof import('expo-notifications');
    const listener = Notifications.addNotificationResponseReceivedListener((response) => {
      const id = response.notification.request.content.data?.reminder_id;
      if (id) Linking.openURL(Linking.createURL(`reminders/${id}`));
    });
    return () => listener.remove();
  } catch {
    return () => undefined;
  }
}

export async function clearReminders(): Promise<void> {
  try {
    const Notifications = require('expo-notifications') as typeof import('expo-notifications');
    await Notifications.cancelAllScheduledNotificationsAsync();
  } catch {
    // nothing was scheduled
  }
}
