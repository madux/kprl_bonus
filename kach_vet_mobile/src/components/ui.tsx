/** The mobile form of the web app's components: same tokens, same states. */
import { Image } from 'expo-image';
import { ReactNode, useEffect } from 'react';
import {
  ActivityIndicator, Modal, Pressable, RefreshControl, ScrollView, StyleProp, Text, TextStyle, useWindowDimensions, View, ViewStyle,
} from 'react-native';
import Animated, {
  FadeInDown, useAnimatedProps, useAnimatedStyle, useReducedMotion, useSharedValue, withRepeat, withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Svg, { Path, SvgXml } from 'react-native-svg';

import { fileSource } from '../api/client';
import { useSession } from '../store/session';
import { motion, radius, space, textStyle, useColors, Variant } from '../theme';
import { kachVetIcons } from '../theme/icons';

export type IconName = keyof typeof kachVetIcons;

export function Icon({ name, size = 22, color }: { name: IconName; size?: number; color?: string }) {
  const colors = useColors();
  const xml = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="${color ?? colors.text}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${kachVetIcons[name] ?? ''}</svg>`;
  return <SvgXml xml={xml} width={size} height={size} />;
}

export function T({ v = 'body', muted, color, style, children, lines }: {
  v?: Variant; muted?: boolean; color?: string; style?: StyleProp<TextStyle>; children: ReactNode; lines?: number;
}) {
  const colors = useColors();
  return (
    <Text numberOfLines={lines} style={[textStyle(v), { color: color ?? (muted ? colors['text-2'] : colors.text) }, style]}>
      {children}
    </Text>
  );
}

/** Scrolling page: pull to refresh, readable width on tablets. */
export function Screen({ children, onRefresh, refreshing = false, footer }: {
  children: ReactNode; onRefresh?: () => void; refreshing?: boolean; footer?: ReactNode;
}) {
  const colors = useColors();
  const insets = useSafeAreaInsets();
  return (
    <View style={{ flex: 1, backgroundColor: colors.bg }}>
      <ScrollView
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ padding: space[4], paddingBottom: space[8], gap: space[3], width: '100%', maxWidth: 720, alignSelf: 'center' }}
        refreshControl={onRefresh && <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={colors.primary} />}
      >
        {children}
      </ScrollView>
      {footer && <View style={{ padding: space[4], paddingBottom: space[4] + insets.bottom, width: '100%', maxWidth: 720, alignSelf: 'center' }}>{footer}</View>}
    </View>
  );
}

/** A press shrinks slightly (150 ms); nothing moves under "reduce motion". */
export function Press({ onPress, children, style, label, disabled }: {
  onPress?: () => void; children: ReactNode; style?: StyleProp<ViewStyle>; label?: string; disabled?: boolean;
}) {
  const scale = useSharedValue(1);
  const still = useReducedMotion();
  const animated = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));
  const to = (value: number) => {
    if (!still) scale.value = withTiming(value, { duration: motion.fast });
  };
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: !!disabled }}
      disabled={disabled || !onPress}
      onPress={onPress}
      onPressIn={() => to(0.97)}
      onPressOut={() => to(1)}
    >
      <Animated.View style={[style, animated, disabled && { opacity: 0.5 }]}>{children}</Animated.View>
    </Pressable>
  );
}

export function Button({ title, onPress, kind = 'primary', busy, disabled, icon }: {
  title: string; onPress: () => void; kind?: 'primary' | 'secondary' | 'danger' | 'text'; busy?: boolean; disabled?: boolean; icon?: IconName;
}) {
  const colors = useColors();
  const fill = kind === 'primary' ? colors.primary : kind === 'secondary' ? colors.card : 'transparent';
  const ink = kind === 'primary' ? colors['on-primary'] : kind === 'danger' ? colors.danger : colors.primary;
  return (
    <Press
      onPress={onPress}
      disabled={disabled || busy}
      label={title}
      style={{
        minHeight: kind === 'text' ? 48 : 52, borderRadius: radius.md, backgroundColor: fill, flexDirection: 'row', gap: space[2],
        alignItems: 'center', justifyContent: 'center', paddingHorizontal: space[4],
        borderWidth: kind === 'secondary' || kind === 'danger' ? 1 : 0, borderColor: kind === 'danger' ? colors.danger : colors.border,
      }}
    >
      {busy ? <ActivityIndicator color={ink} /> : icon && <Icon name={icon} size={20} color={ink} />}
      <T v="label" color={ink}>{title}</T>
    </Press>
  );
}

export function Card({ children, onPress, style, tone }: {
  children: ReactNode; onPress?: () => void; style?: StyleProp<ViewStyle>; tone?: 'danger' | 'warning' | 'success' | 'info';
}) {
  const colors = useColors();
  const back = tone ? colors[tone === 'info' ? 'primary-tint' : (`${tone}-tint` as const)] : colors.card;
  const body = [{ backgroundColor: back, borderRadius: radius.lg, borderWidth: 1, borderColor: colors.border, padding: space[4], gap: space[2] }, style];
  return onPress ? <Press onPress={onPress} style={body}>{children}</Press> : <View style={body}>{children}</View>;
}

/** A list row with an icon or photo, two lines and an optional action. */
export function Row({ title, sub, icon, photo, onPress, right, late }: {
  title: string; sub?: string | null; icon?: IconName; photo?: string | null; onPress?: () => void; right?: ReactNode; late?: boolean;
}) {
  const colors = useColors();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: space[2] }}>
      <View style={{ flex: 1 }}>
        <Press onPress={onPress} label={title} style={{ flexDirection: 'row', alignItems: 'center', gap: space[3], minHeight: 56 }}>
          {photo ? <Photo path={photo} size={44} /> : icon ? (
            <View style={{ width: 44, height: 44, borderRadius: radius.md, backgroundColor: colors['primary-tint'], alignItems: 'center', justifyContent: 'center' }}>
              <Icon name={icon} color={colors.primary} />
            </View>
          ) : null}
          <View style={{ flex: 1 }}>
            <T v="label" lines={2}>{title}</T>
            {!!sub && <T v="caption" muted={!late} color={late ? colors.danger : undefined} lines={2}>{sub}</T>}
          </View>
          {!right && onPress && <Icon name="chev" size={18} color={colors['text-2']} />}
        </Press>
      </View>
      {right}
    </View>
  );
}

/** A private or public image from the server. Data saver leaves a placeholder. */
export function Photo({ path, size, height }: { path: string | null | undefined; size?: number; height?: number }) {
  const colors = useColors();
  const saver = useSession((s) => s.dataSaver);
  const box = { width: size ?? ('100%' as const), height: height ?? size ?? 180, borderRadius: radius.md, backgroundColor: colors.sunken };
  if (!path || saver) {
    return <View style={[box, { alignItems: 'center', justifyContent: 'center' }]}><Icon name="file" color={colors['text-2']} /></View>;
  }
  return <Image source={fileSource(path)} style={box} contentFit="cover" transition={motion.base} />;
}

export function Chips<V extends string | number>({ options, value, onChange }: {
  options: { id: V; label: string }[]; value: V | null | undefined; onChange: (value: V) => void;
}) {
  const colors = useColors();
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space[2] }}>
      {options.map((option) => {
        const on = option.id === value;
        return (
          <Pressable
            key={String(option.id)}
            accessibilityRole="button"
            accessibilityState={{ selected: on }}
            onPress={() => onChange(option.id)}
            style={{
              minHeight: 48, justifyContent: 'center', paddingHorizontal: space[4], borderRadius: radius.pill, borderWidth: 1,
              borderColor: on ? colors.primary : colors.border, backgroundColor: on ? colors.primary : colors.card,
            }}
          >
            <T v="label" color={on ? colors['on-primary'] : colors.text}>{option.label}</T>
          </Pressable>
        );
      })}
    </View>
  );
}

export function Heading({ children }: { children: ReactNode }) {
  return <T v="overline" muted style={{ textTransform: 'uppercase', marginTop: space[2] }}>{children}</T>;
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  const colors = useColors();
  const still = useReducedMotion();
  const opacity = useSharedValue(1);
  useEffect(() => {
    if (!still) opacity.value = withRepeat(withTiming(0.4, { duration: motion.slow }), -1, true);
  }, [still, opacity]);
  const animated = useAnimatedStyle(() => ({ opacity: opacity.value }));
  return (
    <Animated.View style={[{ gap: space[3] }, animated]} accessibilityLabel="Loading">
      {Array.from({ length: rows }, (_, i) => <View key={i} style={{ height: 64, borderRadius: radius.lg, backgroundColor: colors.sunken }} />)}
    </Animated.View>
  );
}

export function Empty({ text, action, onAction }: { text: string; action?: string; onAction?: () => void }) {
  const colors = useColors();
  return (
    <View style={{ alignItems: 'center', gap: space[3], paddingVertical: space[8] }}>
      <Icon name="inbox" size={36} color={colors['text-2']} />
      <T muted style={{ textAlign: 'center' }}>{text}</T>
      {action && onAction && <Button title={action} onPress={onAction} />}
    </View>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return <Empty text={error instanceof Error ? error.message : 'Something went wrong.'} action="Try again" onAction={onRetry} />;
}

/** Loading, error and data in one place. */
export function Loaded<D>({ query, rows, children }: {
  query: { data: D | undefined; error: unknown; refetch: () => unknown }; rows?: number; children: (data: D) => ReactNode;
}) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  return <Skeleton rows={rows} />;
}

/** List entry: each item follows the one before by a beat. */
export function Stagger({ index, children }: { index: number; children: ReactNode }) {
  const still = useReducedMotion();
  return <Animated.View entering={still ? undefined : FadeInDown.delay(Math.min(index, 8) * 40).duration(motion.base)}>{children}</Animated.View>;
}

const AnimatedPath = Animated.createAnimatedComponent(Path);

/** The "done" check mark draws itself. */
export function CheckDraw({ size = 64 }: { size?: number }) {
  const colors = useColors();
  const still = useReducedMotion();
  const offset = useSharedValue(still ? 0 : 24);
  useEffect(() => {
    offset.value = withTiming(0, { duration: still ? 0 : motion.slow });
  }, [offset, still]);
  const props = useAnimatedProps(() => ({ strokeDashoffset: offset.value }));
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none" accessibilityLabel="Done">
      <AnimatedPath d="M20 6 9 17l-5-5" stroke={colors.success} strokeWidth={3} strokeLinecap="round" strokeLinejoin="round"
        strokeDasharray={24} animatedProps={props} />
    </Svg>
  );
}

export function Sheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const colors = useColors();
  const insets = useSafeAreaInsets();
  const still = useReducedMotion();
  const { height } = useWindowDimensions();
  return (
    <Modal visible={open} transparent animationType={still ? 'none' : 'slide'} onRequestClose={onClose}>
      <Pressable style={{ flex: 1, backgroundColor: colors.scrim }} onPress={onClose} accessibilityLabel="Close" />
      <View style={{ backgroundColor: colors.card, borderTopLeftRadius: radius.lg, borderTopRightRadius: radius.lg, maxHeight: height * 0.8 }}>
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: space[4], paddingBottom: space[4] + insets.bottom, gap: space[3] }}>
          <T v="h3">{title}</T>
          {children}
        </ScrollView>
      </View>
    </Modal>
  );
}
