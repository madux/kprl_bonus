/** Shop: buy box, cart, checkout and orders. Money needs a connection, so nothing here goes through the outbox. */
import * as Crypto from 'expo-crypto';
import { useEffect, useRef, useState } from 'react';
import { Alert, AppState, Linking, Pressable, View } from 'react-native';
import Animated, { ZoomIn, useReducedMotion } from 'react-native-reanimated';

import { send } from '../api/client';
import type { Cart, CheckoutOptions, Id, Order, OrderCard, Page, ShopOffer } from '../api/types';
import { Form } from '../components/Form';
import { Button, Card, Chips, Empty, Heading, Icon, Loaded, Photo, Row, Screen, Sheet, T } from '../components/ui';
import { openPdf } from '../features/media';
import { refreshAll, useApi } from '../features/queries';
import { day, naira } from '../lib/format';
import { useSession } from '../store/session';
import { radius, space, useColors } from '../theme';
import { useNav, useParams } from './shared';

const failed = (error: unknown) => Alert.alert('Not done', (error as Error).message);

export function Line({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  const v = strong ? 'h3' : 'body';
  return (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: space[3] }}>
      <View style={{ flex: 1 }}><T v={v}>{label}</T></View>
      <T v={v}>{value}</T>
    </View>
  );
}

function Stepper({ value, onChange, label }: { value: number; onChange: (value: number) => void; label: string }) {
  const colors = useColors();
  const step = (by: number, name: string, sign: string) => (
    <Pressable accessibilityRole="button" accessibilityLabel={`${name} ${label}`} onPress={() => onChange(Math.min(999, Math.max(1, value + by)))}
      style={{ width: 48, height: 48, alignItems: 'center', justifyContent: 'center' }}>
      <T v="h3">{sign}</T>
    </Pressable>
  );
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', alignSelf: 'flex-start', borderWidth: 1, borderColor: colors.border, borderRadius: radius.md }}>
      {step(-1, 'One less', '−')}
      <View style={{ minWidth: 32, alignItems: 'center' }}><T v="label">{value}</T></View>
      {step(1, 'One more', '+')}
    </View>
  );
}

export function Choice({ on, onPress, title, sub, right }: { on: boolean; onPress: () => void; title: string; sub?: string; right?: string }) {
  const colors = useColors();
  return (
    <Pressable accessibilityRole="radio" accessibilityState={{ checked: on }} onPress={onPress}
      style={{ flexDirection: 'row', alignItems: 'center', gap: space[3], minHeight: 56, padding: space[3], borderWidth: 1, borderRadius: radius.md,
        borderColor: on ? colors.primary : colors.border, backgroundColor: on ? colors['primary-tint'] : colors.card }}>
      <View style={{ width: 20, height: 20, borderRadius: 10, borderWidth: on ? 6 : 2, borderColor: on ? colors.primary : colors.border }} />
      <View style={{ flex: 1 }}>
        <T v="label">{title}</T>
        {!!sub && <T v="caption" muted>{sub}</T>}
      </View>
      {!!right && <T>{right}</T>}
    </Pressable>
  );
}

/** Price, pack, quantity and "Add to cart" on the product screen. */
export function BuyBox({ shop }: { shop: ShopOffer }) {
  const nav = useNav();
  const colors = useColors();
  const still = useReducedMotion();
  const [id, setId] = useState(shop.variants[0].id);
  const [quantity, setQuantity] = useState(1);
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState(0);
  const variant = shop.variants.find((v) => v.id === id) ?? shop.variants[0];
  const stock = { in: 'In stock', low: 'Low stock', out: 'Out of stock' }[variant.stock];

  const add = async () => {
    setBusy(true);
    try {
      await send('POST', '/cart/lines', { product_id: variant.id, add: quantity });
      setAdded((n) => n + 1);
      refreshAll();
    } catch (error) {
      failed(error);
    }
    setBusy(false);
  };

  return (
    <Card>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
        <T v="h2">{naira(variant.price_kobo)}</T>
        <T v="label" color={variant.stock === 'out' ? colors.danger : colors.primary}>{stock}</T>
      </View>
      {shop.variants.length > 1
        ? <Chips options={shop.variants.map((v, i) => ({ id: v.id, label: v.label ?? `Option ${i + 1}` }))} value={variant.id} onChange={setId} />
        : !!variant.label && <T muted>{variant.label}</T>}
      {variant.stock === 'out' ? (
        <Button kind="secondary" title="Notify me" onPress={async () => {
          try {
            await send('POST', '/stock-alerts', { product_id: variant.id });
            Alert.alert('Done', "We'll tell you when it is back.");
          } catch (error) {
            failed(error);
          }
        }} />
      ) : variant.problem ? (
        <T muted>{variant.problem}</T>
      ) : (
        <>
          <Stepper value={quantity} onChange={setQuantity} label="of this product" />
          <Button title="Add to cart" icon="bag" busy={busy} onPress={add} />
          {added > 0 && (
            <Animated.View key={added} entering={still ? undefined : ZoomIn}>
              <Button kind="text" title="Added. View cart" icon="check" onPress={() => nav.go('Cart')} />
            </Animated.View>
          )}
        </>
      )}
    </Card>
  );
}

export function CartScreen() {
  const nav = useNav();
  const colors = useColors();
  const query = useApi<Cart>('/cart');
  const [busy, setBusy] = useState(false);

  const set = async (variant: Id, quantity: number) => {
    setBusy(true);
    try {
      await send('POST', '/cart/lines', { product_id: variant, quantity });
    } catch (error) {
      failed(error);
    }
    await refreshAll();
    setBusy(false);
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={query} rows={3}>
        {(cart) => !cart.lines.length ? <Empty text="Your cart is empty." action="Browse products" onAction={() => nav.go('Tabs', { screen: 'Products' })} /> : (
          <>
            {cart.lines.map((line) => (
              <Card key={line.id}>
                <Row title={line.name} sub={[line.pack, naira(line.unit_price_kobo)].filter(Boolean).join(' · ')} photo={line.image_url} icon="shield" />
                {line.changed_from_kobo != null && <T color={colors.warning}>Price updated from {naira(line.changed_from_kobo)} to {naira(line.unit_price_kobo)}</T>}
                {!!line.problem && <T color={colors.warning}>{line.problem}</T>}
                <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
                  <Stepper value={line.quantity} onChange={(n) => !busy && set(line.variant_id, n)} label={`of ${line.name}`} />
                  <T v="label">{naira(line.total_kobo)}</T>
                </View>
                <Button kind="text" title="Remove" disabled={busy} onPress={() => set(line.variant_id, 0)} />
              </Card>
            ))}
            <Card>
              <Line label="Items" value={naira(cart.items_kobo)} strong />
              {!!cart.tax_kobo && <Line label="Includes VAT" value={naira(cart.tax_kobo)} />}
              <Line label="Delivery" value={cart.delivery_estimate_kobo ? `about ${naira(cart.delivery_estimate_kobo)}` : 'at checkout'} />
            </Card>
            <Button title="Checkout" disabled={busy || cart.lines.some((l) => l.problem)} onPress={() => nav.go('Checkout')} />
          </>
        )}
      </Loaded>
    </Screen>
  );
}

export function CheckoutScreen() {
  const nav = useNav();
  const [state, setState] = useState<Id | null>(null);
  const [way, setWay] = useState<'delivery' | 'pickup'>('delivery');
  const [address, setAddress] = useState<Id | null>(null);
  const [pickup, setPickup] = useState<Id | null>(null);
  const [payment, setPayment] = useState<'paystack' | 'cod'>('paystack');
  const [sheet, setSheet] = useState<'address' | 'state' | null>(null);
  const [busy, setBusy] = useState(false);
  const key = useRef(Crypto.randomUUID());
  const phone = useSession((s) => s.user?.phone);
  const cart = useApi<Cart>('/cart');
  const options = useApi<CheckoutOptions>(`/checkout/options${state ? `?state=${state}` : ''}`);

  const o = options.data;
  const chosen = o?.addresses.find((a) => a.id === address) ?? o?.addresses[0];
  const paying = o && !o.can_pay_online && o.can_pay_on_delivery ? 'cod' : payment;
  const fee = way === 'pickup' ? 0 : chosen?.fee_kobo ?? null;

  const place = async () => {
    setBusy(true);
    try {
      const result = await send<{ order_id?: Id; pay_url?: string | null; price_changed?: boolean }>(
        'POST', '/checkout', { fulfilment: way, payment: paying, address_id: chosen?.id, pickup_id: pickup }, { key: key.current });
      await refreshAll();
      if (result.price_changed) {
        Alert.alert('A price changed', 'Check your cart before you pay.');
        return nav.replace('Cart');
      }
      nav.replace('Order', { id: result.order_id });
      if (result.pay_url) await Linking.openURL(result.pay_url);
    } catch (error) {
      key.current = Crypto.randomUUID();
      failed(error);
      setBusy(false);
    }
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={cart} rows={2}>
        {(c) => (
          <Loaded query={options} rows={3}>
            {(data) => {
              const total = c.items_kobo + (fee ?? 0);
              const where = way === 'delivery' ? chosen && fee : pickup;
              const can = paying === 'cod' ? data.can_pay_on_delivery : data.can_pay_online;
              return (
                <>
                  <Chips options={[{ id: 'delivery', label: 'Delivery' }, { id: 'pickup', label: 'Pick up' }]} value={way} onChange={setWay} />
                  {way === 'delivery' ? (
                    <>
                      {data.addresses.map((a) => (
                        <Choice key={a.id} on={a.id === chosen?.id} onPress={() => setAddress(a.id)} title={a.street}
                          sub={[a.landmark, a.lga, a.state, a.phone].filter(Boolean).join(' · ')} right={a.fee_kobo ? naira(a.fee_kobo) : 'Pickup only'} />
                      ))}
                      <Button kind="secondary" title="Add an address" onPress={() => setSheet('address')} />
                      {!!data.delivery_time && <T muted>{data.delivery_time}</T>}
                    </>
                  ) : (
                    <>
                      <Button kind="secondary" title={data.states.find((s) => s.id === data.state_id)?.name ?? 'Choose a state'} onPress={() => setSheet('state')} />
                      {!data.pickups.length && <T muted>No distributor is listed in this state yet.</T>}
                      {data.pickups.map((p) => (
                        <Choice key={p.id} on={p.id === pickup} onPress={() => setPickup(p.id)} title={p.name} sub={[p.address, p.hours].filter(Boolean).join(' · ')} />
                      ))}
                    </>
                  )}

                  <Heading>Payment</Heading>
                  {data.can_pay_online
                    ? <Choice on={paying === 'paystack'} onPress={() => setPayment('paystack')} title="Card, bank transfer or USSD" sub="On Paystack's secure page" />
                    : <T muted>Online payment is not set up yet.</T>}
                  {data.can_pay_on_delivery && <Choice on={paying === 'cod'} onPress={() => setPayment('cod')} title="Pay on delivery" sub="Your account is approved for this" />}

                  <Heading>Your order</Heading>
                  <Card>
                    {c.lines.map((l) => <Line key={l.id} label={`${l.quantity} × ${l.name}`} value={naira(l.total_kobo)} />)}
                    <Line label="Delivery" value={way === 'pickup' ? 'Free' : fee ? naira(fee) : '–'} />
                    <Line label="Total" value={naira(total)} strong />
                  </Card>
                  <Button title={paying === 'cod' ? 'Place order' : `Pay ${naira(total)}`} busy={busy}
                    disabled={!where || !can || !c.lines.length || c.lines.some((l) => l.problem)} onPress={place} />

                  <Sheet open={sheet === 'state'} onClose={() => setSheet(null)} title="State">
                    <Chips options={data.states.map((s) => ({ id: s.id, label: s.name }))} value={data.state_id}
                      onChange={(id) => { setState(id); setPickup(null); setSheet(null); }} />
                  </Sheet>
                  <Sheet open={sheet === 'address'} onClose={() => setSheet(null)} title="New address">
                    <Form
                      submit="Save address"
                      initial={{ phone: phone ?? '' }}
                      fields={[
                        { name: 'state_id', label: 'State', type: 'choice', required: true, options: data.states.map((s) => ({ id: s.id, label: s.name })) },
                        { name: 'lga', label: 'LGA', required: true },
                        { name: 'street', label: 'Address', required: true },
                        { name: 'landmark', label: 'Landmark' },
                        { name: 'phone', label: 'Phone number', required: true },
                      ]}
                      onSubmit={async (values) => {
                        const saved = await send<{ id: Id }>('POST', '/addresses', { ...values, state_id: Number(values.state_id) });
                        setAddress(saved.id);
                        setSheet(null);
                        await refreshAll();
                      }}
                    />
                  </Sheet>
                </>
              );
            }}
          </Loaded>
        )}
      </Loaded>
    </Screen>
  );
}

export function OrdersScreen() {
  const nav = useNav();
  const query = useApi<Page<OrderCard>>('/orders?limit=50');
  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={query} rows={3}>
        {(page) => !page.items.length ? <Empty text="No orders yet." /> : (
          <>
            {page.items.map((o) => (
              <Card key={o.id}>
                <Row title={`${o.name} · ${naira(o.total_kobo)}`} sub={`${o.status_label} · ${day(o.placed_on)} · ${o.summary}`} icon="bag"
                  onPress={() => nav.go('Order', { id: o.id })} />
              </Card>
            ))}
          </>
        )}
      </Loaded>
    </Screen>
  );
}

export function OrderScreen() {
  const nav = useNav();
  const colors = useColors();
  const still = useReducedMotion();
  const { id } = useParams<{ id: Id }>();
  const query = useApi<Order>(`/orders/${id}`);
  const [busy, setBusy] = useState(false);
  const unpaid = !!query.data?.can_pay;

  // back from Paystack's page: the server asks Paystack, the phone never decides
  useEffect(() => {
    if (!unpaid) return;
    const verify = () => send('POST', `/orders/${id}/verify`, {}).then(() => refreshAll()).catch(() => {});
    verify();
    const watch = AppState.addEventListener('change', (state) => state === 'active' && verify());
    return () => watch.remove();
  }, [id, unpaid]);

  const act = async (action: 'pay' | 'cancel' | 'reorder') => {
    setBusy(true);
    try {
      const result = await send<{ pay_url?: string; left_out?: string[] }>('POST', `/orders/${id}/${action}`, {});
      await refreshAll();
      if (result.pay_url) await Linking.openURL(result.pay_url);
      if (action === 'reorder') {
        if (result.left_out?.length) Alert.alert('Not available now', result.left_out.join(', '));
        nav.go('Cart');
      }
    } catch (error) {
      failed(error);
    }
    setBusy(false);
  };

  return (
    <Screen onRefresh={() => refreshAll()}>
      <Loaded query={query}>
        {(o) => (
          <>
            <T v="h1">{o.name}</T>
            <T muted>{o.status_label} · {day(o.placed_on)}</T>
            {o.can_pay && (
              <Card>
                <T>We have not received the payment yet.</T>
                <Button title={`Pay ${naira(o.total_kobo)}`} busy={busy} onPress={() => act('pay')} />
                <Button kind="text" title="Cancel order" onPress={() => act('cancel')} />
              </Card>
            )}
            {o.status !== 'cancelled' && (
              <Card>
                {o.timeline.map((step, i) => (
                  <View key={step.id} style={{ flexDirection: 'row', alignItems: 'center', gap: space[3], minHeight: 36 }}
                    accessibilityLabel={`${step.label}, ${step.done ? 'done' : 'not yet'}`}>
                    {step.done ? (
                      <Animated.View entering={still ? undefined : ZoomIn.delay(i * 120)}
                        style={{ width: 24, height: 24, borderRadius: 12, backgroundColor: colors.success, alignItems: 'center', justifyContent: 'center' }}>
                        <Icon name="check" size={14} color={colors.card} />
                      </Animated.View>
                    ) : <View style={{ width: 24, height: 24, borderRadius: 12, borderWidth: 2, borderColor: colors.border }} />}
                    <View style={{ flex: 1 }}><T>{step.label}</T></View>
                    <T v="caption" muted>{day(step.at)}</T>
                  </View>
                ))}
              </Card>
            )}
            <Heading>{o.fulfilment === 'pickup' ? 'Pick up at' : 'Deliver to'}</Heading>
            <Card>
              <T>{o.to}</T>
              {!!o.handled_by && o.fulfilment === 'delivery' && <T v="caption" muted>Handled by {[o.handled_by.name, o.handled_by.phone].filter(Boolean).join(' · ')}</T>}
            </Card>
            <Heading>Items</Heading>
            <Card>
              {o.lines.map((l) => <Line key={l.id} label={`${l.quantity} × ${l.name}`} value={naira(l.total_kobo)} />)}
              {!!o.delivery_kobo && <Line label="Delivery" value={naira(o.delivery_kobo)} />}
              <Line label="Total" value={naira(o.total_kobo)} strong />
            </Card>
            {!!o.invoice_url && <Button kind="secondary" title="Download invoice (PDF)" icon="file" onPress={() => openPdf(o.invoice_url!, `${o.name}.pdf`).catch(failed)} />}
            <Button kind="secondary" title="Reorder" busy={busy} onPress={() => act('reorder')} />
            <Button kind="text" title="Need help with this order?"
              onPress={() => nav.go('CaseForm', { productId: o.lines[0]?.product_id, subject: `Help with order ${o.name}` })} />
          </>
        )}
      </Loaded>
    </Screen>
  );
}
