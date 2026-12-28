import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { DarkTheme, DefaultTheme, LinkingOptions, NavigationContainer } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import * as Linking from 'expo-linking';
import { ComponentType } from 'react';
import { Pressable, useColorScheme, useWindowDimensions, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { Icon, IconName, Photo, T } from '../components/ui';
import { useApi } from '../features/queries';
import { AccountScreen, SyncScreen } from '../screens/account';
import { AnimalFormScreen, AnimalScreen, AnimalsScreen, EventFormScreen } from '../screens/animals';
import { ArticleScreen, LearnScreen, ProductScreen, ProductsScreen } from '../screens/content';
import { DayFormScreen, FarmFormScreen, FarmScreen, FarmsScreen, UnitFormScreen, UnitScreen } from '../screens/farms';
import { HomeScreen } from '../screens/home';
import { AnimalStatusScreen, CloseUnitScreen, DistributorsScreen, InviteScreen, ProgrammeScreen, TeamScreen } from '../screens/more';
import { CartScreen, CheckoutScreen, OrderScreen, OrdersScreen } from '../screens/shop';
import { CallRing } from '../screens/calls';
import { AssistantChatScreen, AssistantScreen } from '../screens/assistant';
import { AppointmentFormScreen, AppointmentScreen, AppointmentsScreen } from '../screens/appointments';
import { DistributorOrderScreen, DistributorOrdersScreen } from '../screens/distributor';
import { ProCaseScreen, ProScreen } from '../screens/pro';
import { NotificationsScreen, ReminderFormScreen, ReminderScreen, RemindersScreen } from '../screens/reminders';
import { useNav } from '../screens/shared';
import { CaseFormScreen, CaseScreen, VetScreen } from '../screens/vet';
import { useOutbox } from '../store/outbox';
import { useSession } from '../store/session';
import { font, space, useColors } from '../theme';

const Tabs = createBottomTabNavigator();
const Stack = createNativeStackNavigator();

/** Search, bell (up to 9+) and avatar, on every tab. */
function HeaderActions() {
  const nav = useNav();
  const colors = useColors();
  const unread = useApi<{ count: number }>('/notifications/unread-count').data?.count ?? 0;
  const cart = useApi<{ count: number }>('/cart/count').data?.count ?? 0;
  const profile = useApi<{ photo_url: string | null }>('/me/profile').data;
  const target = { width: 48, height: 48, alignItems: 'center' as const, justifyContent: 'center' as const };
  return (
    <View style={{ flexDirection: 'row', marginRight: space[2] }}>
      <Pressable accessibilityRole="button" accessibilityLabel="Search products" style={target} onPress={() => nav.go('Tabs', { screen: 'Products' })}>
        <Icon name="search" />
      </Pressable>
      <Pressable accessibilityRole="button" accessibilityLabel={`Cart, ${cart} items`} style={target} onPress={() => nav.go('Cart')}>
        <Icon name="bag" />
        {cart > 0 && (
          <View style={{ position: 'absolute', top: 4, right: 4, minWidth: 20, borderRadius: 10, backgroundColor: colors.primary, alignItems: 'center' }}>
            <T v="overline" color={colors['on-primary']}>{cart > 9 ? '9+' : String(cart)}</T>
          </View>
        )}
      </Pressable>
      <Pressable accessibilityRole="button" accessibilityLabel={`Notifications, ${unread} unread`} style={target} onPress={() => nav.go('Notifications')}>
        <Icon name="bell" />
        {unread > 0 && (
          <View style={{ position: 'absolute', top: 4, right: 4, minWidth: 20, borderRadius: 10, backgroundColor: colors.danger, alignItems: 'center' }}>
            <T v="overline" color={colors.card}>{unread > 9 ? '9+' : String(unread)}</T>
          </View>
        )}
      </Pressable>
      <Pressable accessibilityRole="button" accessibilityLabel="Account" style={target} onPress={() => nav.go('Account')}>
        {profile?.photo_url ? <Photo path={profile.photo_url} size={32} /> : <Icon name="user" />}
      </Pressable>
    </View>
  );
}

function TabScreens() {
  const colors = useColors();
  const farmer = useSession((s) => !!s.user?.has_farm);
  const wide = useWindowDimensions().width >= 768;
  const still = useReducedMotion();
  const tab = (name: string, component: ComponentType, title: string, icon: IconName) => (
    <Tabs.Screen name={name} component={component} options={{ title, tabBarIcon: ({ color }) => <Icon name={icon} color={String(color)} /> }} />
  );
  return (
    <Tabs.Navigator
      screenOptions={{
        headerRight: () => <HeaderActions />,
        headerStyle: { backgroundColor: colors.card },
        headerTitleStyle: { fontFamily: font[600], color: colors.text },
        tabBarActiveTintColor: colors.primary,
        tabBarInactiveTintColor: colors['text-2'],
        tabBarLabelStyle: { fontFamily: font[500] },
        tabBarStyle: { backgroundColor: colors.card, borderColor: colors.border },
        tabBarPosition: wide ? 'left' : 'bottom',
        animation: still ? 'none' : 'shift',
      }}
    >
      {tab('Home', HomeScreen, 'Home', 'home')}
      {farmer ? tab('MyFarm', FarmsScreen, 'My Farm', 'building') : tab('MyAnimals', AnimalsScreen, 'My Animals', 'target')}
      {tab('Products', ProductsScreen, 'Products', 'shield')}
      {tab('LearnTab', LearnScreen, 'Learn', 'file')}
      {tab('Vet', VetScreen, 'Ask a Vet', 'send')}
    </Tabs.Navigator>
  );
}

const SCREENS: [string, ComponentType, string][] = [
  ['Animals', AnimalsScreen, 'My animals'],
  ['Animal', AnimalScreen, 'Animal'],
  ['AnimalForm', AnimalFormScreen, 'Animal details'],
  ['EventForm', EventFormScreen, 'Health record'],
  ['Farms', FarmsScreen, 'My farm'],
  ['Farm', FarmScreen, 'Farm'],
  ['FarmForm', FarmFormScreen, 'Add a farm'],
  ['Unit', UnitScreen, 'Flock'],
  ['UnitForm', UnitFormScreen, 'Add a flock'],
  ['DayForm', DayFormScreen, 'Daily record'],
  ['Reminders', RemindersScreen, 'Reminders'],
  ['Reminder', ReminderScreen, 'Reminder'],
  ['ReminderForm', ReminderFormScreen, 'Reminder details'],
  ['Notifications', NotificationsScreen, 'Notifications'],
  ['Product', ProductScreen, 'Product'],
  ['Learn', LearnScreen, 'Learn'],
  ['Article', ArticleScreen, 'Article'],
  ['CaseForm', CaseFormScreen, 'Ask a vet'],
  ['Case', CaseScreen, 'Request'],
  ['Account', AccountScreen, 'Account'],
  ['AnimalStatus', AnimalStatusScreen, 'Sold, given away or died'],
  ['CloseUnit', CloseUnitScreen, 'Close flock'],
  ['Programme', ProgrammeScreen, 'Vaccination programme'],
  ['Team', TeamScreen, 'Team'],
  ['Invite', InviteScreen, 'Invite'],
  ['Distributors', DistributorsScreen, 'Where to buy'],
  ['Sync', SyncScreen, 'Waiting to be sent'],
  ['Cart', CartScreen, 'Cart'],
  ['Checkout', CheckoutScreen, 'Checkout'],
  ['Orders', OrdersScreen, 'Orders'],
  ['Order', OrderScreen, 'Order'],
  ['Appointments', AppointmentsScreen, 'Appointments'],
  ['AppointmentForm', AppointmentFormScreen, 'Book'],
  ['Appointment', AppointmentScreen, 'Appointment'],
  ['Assistant', AssistantScreen, 'Assistant'],
  ['AssistantChat', AssistantChatScreen, 'Assistant'],
  ['Pro', ProScreen, 'Pro mode'],
  ['ProCase', ProCaseScreen, 'Case'],
  ['DistributorOrders', DistributorOrdersScreen, 'Distributor orders'],
  ['DistributorOrder', DistributorOrderScreen, 'Order'],
];

/** kachcare://animals/3 and the other server paths open the matching screen. */
const linking: LinkingOptions<any> = {
  prefixes: ['kachcare://', Linking.createURL('/')],
  config: {
    screens: {
      Animal: { path: 'animals/:id', parse: { id: Number } },
      Invite: 'farm-invites/:token',
      Unit: { path: 'units/:id', parse: { id: Number } },
      Farm: { path: 'farms/:id', parse: { id: Number } },
      Reminder: { path: 'reminders/:id', parse: { id: Number } },
      Case: { path: 'vet/cases/:id', parse: { id: Number } },
      Product: { path: 'products/:id', parse: { id: Number } },
      Article: { path: 'learn/a/:id', parse: { id: Number } },
      Order: { path: 'orders/:id', parse: { id: Number } },
      Orders: 'orders',
      Cart: 'cart',
      Appointment: { path: 'appointments/:id', parse: { id: Number } },
      Appointments: 'appointments',
      AssistantChat: { path: 'assistant/:id', parse: { id: Number } },
      Assistant: 'assistant',
      ProCase: { path: 'pro/cases/:id', parse: { id: Number } },
      Pro: 'pro',
      DistributorOrder: { path: 'distributor/orders/:id', parse: { id: Number } },
      DistributorOrders: 'distributor',
    },
  },
};

function OfflineStrip() {
  const colors = useColors();
  const items = useOutbox((s) => s.items);
  const stuck = items.filter((i) => i.status !== 'waiting').length;
  if (!items.length) return null;
  return (
    <View style={{ backgroundColor: colors['warning-tint'], paddingHorizontal: space[4], paddingVertical: space[2] }} accessibilityRole="alert">
      <T v="caption" color={colors.warning}>
        {stuck ? `${stuck} change${stuck > 1 ? 's need' : ' needs'} your attention (Account)` : `${items.length} change${items.length > 1 ? 's' : ''} waiting to be sent`}
      </T>
    </View>
  );
}

export function Navigation() {
  const colors = useColors();
  const scheme = useColorScheme();
  const still = useReducedMotion();
  const base = scheme === 'dark' ? DarkTheme : DefaultTheme;
  return (
    <NavigationContainer
      linking={linking}
      theme={{ ...base, colors: { ...base.colors, primary: colors.primary, background: colors.bg, card: colors.card, text: colors.text, border: colors.border } }}
    >
      <Stack.Navigator screenOptions={{ headerTitleStyle: { fontFamily: font[600] }, animation: still ? 'none' : 'default', headerBackButtonDisplayMode: 'minimal' }}>
        <Stack.Screen name="Tabs" component={TabScreens} options={{ headerShown: false }} />
        {SCREENS.map(([name, component, title]) => <Stack.Screen key={name} name={name} component={component} options={{ title }} />)}
      </Stack.Navigator>
      <OfflineStrip />
      <CallRing />
    </NavigationContainer>
  );
}
