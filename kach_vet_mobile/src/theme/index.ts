import { useColorScheme } from 'react-native';

import { kachVetTokens as t } from './tokens';

export const space = t.space;
export const radius = t.radius;
export const motion = t.motion;

export const font = {
  400: 'WorkSans_400Regular',
  500: 'WorkSans_500Medium',
  600: 'WorkSans_600SemiBold',
  700: 'WorkSans_700Bold',
} as const;

export type Variant = keyof typeof t.type;

/** [mobile size, mobile line, desktop size, desktop line, weight] */
export function textStyle(variant: Variant) {
  const [size, line, , , weight] = t.type[variant];
  return { fontSize: size, lineHeight: line, fontFamily: font[weight as keyof typeof font] };
}

export type Colors = Record<keyof typeof t.color.light, string>;
export const useColors = (): Colors => (useColorScheme() === 'dark' ? t.color.dark : t.color.light);
export const breakpoint = t.breakpoint;
