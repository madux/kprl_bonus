/** One form for every screen: fields are described, the server's messages land under their field. */
import { zodResolver } from '@hookform/resolvers/zod';
import DateTimePicker from '@react-native-community/datetimepicker';
import { ReactNode, useMemo, useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Alert, Platform, Pressable, Switch, TextInput, View } from 'react-native';
import { z } from 'zod';

import { ApiError } from '../api/client';
import { day, isoDay } from '../lib/format';
import { radius, space, textStyle, useColors } from '../theme';
import { Button, Chips, T } from './ui';

export type Option = { id: string | number; label: string };
export type Field = {
  name: string;
  label: string;
  type?: 'text' | 'email' | 'phone' | 'password' | 'multiline' | 'number' | 'date' | 'time' | 'choice' | 'switch';
  options?: Option[];
  required?: boolean;
  hint?: string;
  /** Hide the field unless this is true for the values typed so far. */
  when?: (values: Values) => boolean;
};
export type Values = Record<string, any>;

const empty = (v: unknown) => v === undefined || v === null || v === '' || v === false;

export function schema(fields: Field[]) {
  return z.record(z.string(), z.any()).superRefine((values, context) => {
    for (const f of fields) {
      if (f.when && !f.when(values)) continue;
      const value = values[f.name];
      if (f.required && empty(value)) context.addIssue({ code: 'custom', path: [f.name], message: `Enter ${f.label.toLowerCase()}.` });
      else if (f.type === 'number' && !empty(value) && Number.isNaN(Number(value))) context.addIssue({ code: 'custom', path: [f.name], message: 'Enter a number.' });
    }
  });
}

/** What the server expects: numbers as numbers, hidden fields left out. */
export function payload(fields: Field[], values: Values): Values {
  const out: Values = {};
  for (const f of fields) {
    if (f.when && !f.when(values)) continue;
    const value = values[f.name];
    if (f.type === 'number') out[f.name] = empty(value) ? '' : Number(value);
    else if (f.type === 'switch') out[f.name] = !!value;
    else out[f.name] = value ?? '';
  }
  return out;
}

export const ask = (message: string) =>
  new Promise<boolean>((done) =>
    Alert.alert('Please confirm', message, [
      { text: 'Cancel', style: 'cancel', onPress: () => done(false) },
      { text: 'Continue', onPress: () => done(true) },
    ], { cancelable: true, onDismiss: () => done(false) }),
  );

export function Form({ fields, initial = {}, submit, onSubmit, children }: {
  fields: Field[];
  initial?: Values;
  submit: string;
  /** Throws ApiError. `confirm` is added when the person accepts the server's warning. */
  onSubmit: (values: Values) => Promise<void>;
  children?: ReactNode;
}) {
  const colors = useColors();
  const resolver = useMemo(() => zodResolver(schema(fields)), [fields]);
  const { control, handleSubmit, watch, setError, formState } = useForm<Values>({ defaultValues: initial, resolver });
  const [problem, setProblem] = useState('');
  const values = watch();

  const send = async (input: Values, confirm = false): Promise<void> => {
    setProblem('');
    try {
      await onSubmit({ ...payload(fields, input), ...(confirm ? { confirm: true } : {}) });
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === 'confirm_required') {
        if (await ask(error.message)) await send(input, true);
        return;
      }
      let placed = false;
      for (const [name, message] of Object.entries(error.fields ?? {})) {
        if (fields.some((f) => f.name === name)) {
          setError(name, { message });
          placed = true;
        }
      }
      if (!placed) setProblem(Object.values(error.fields ?? {})[0] ?? error.message);
    }
  };

  return (
    <View style={{ gap: space[4] }}>
      {fields.filter((f) => !f.when || f.when(values)).map((f) => (
        <Controller
          key={f.name}
          control={control}
          name={f.name}
          render={({ field, fieldState }) => (
            <View style={{ gap: space[1] }}>
              {f.type !== 'switch' && <T v="label">{f.label}</T>}
              <Input field={f} value={field.value} onChange={field.onChange} invalid={!!fieldState.error} />
              {!!f.hint && !fieldState.error && <T v="caption" muted>{f.hint}</T>}
              {!!fieldState.error && <T v="caption" color={colors.danger}>{String(fieldState.error.message)}</T>}
            </View>
          )}
        />
      ))}
      {children}
      {!!problem && <T color={colors.danger}>{problem}</T>}
      <Button title={submit} busy={formState.isSubmitting} onPress={handleSubmit((input) => send(input))} />
    </View>
  );
}

function Input({ field, value, onChange, invalid }: { field: Field; value: any; onChange: (v: any) => void; invalid: boolean }) {
  const colors = useColors();
  const [picking, setPicking] = useState(false);
  const box = {
    minHeight: 52, borderRadius: radius.md, borderWidth: 1, borderColor: invalid ? colors.danger : colors.border,
    backgroundColor: colors.card, paddingHorizontal: space[4],
  };
  const type = field.type ?? 'text';

  if (type === 'choice') return <Chips options={field.options ?? []} value={value} onChange={(v) => onChange(v === value && !field.required ? '' : v)} />;
  if (type === 'switch') {
    return (
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space[3], minHeight: 48 }}>
        <View style={{ flex: 1 }}><T>{field.label}</T></View>
        <Switch value={!!value} onValueChange={onChange} trackColor={{ true: colors.primary }} accessibilityLabel={field.label} />
      </View>
    );
  }
  if (type === 'date' || type === 'time') {
    const current = type === 'date'
      ? value ? new Date(`${value}T12:00:00`) : new Date()
      : new Date(`${isoDay()}T${value || '07:00'}:00`);
    return (
      <View>
        <Pressable accessibilityRole="button" accessibilityLabel={field.label} onPress={() => setPicking(true)} style={[box, { justifyContent: 'center' }]}>
          <T muted={!value}>{value ? (type === 'date' ? day(value) : value) : `Choose a ${type}`}</T>
        </Pressable>
        {picking && (
          <DateTimePicker
            value={current}
            mode={type}
            is24Hour
            onChange={(event, picked) => {
              setPicking(Platform.OS === 'ios');
              if (event.type === 'dismissed' || !picked) return setPicking(false);
              onChange(type === 'date' ? isoDay(picked) : picked.toTimeString().slice(0, 5));
            }}
          />
        )}
      </View>
    );
  }
  return (
    <TextInput
      accessibilityLabel={field.label}
      value={value === undefined || value === null ? '' : String(value)}
      onChangeText={onChange}
      multiline={type === 'multiline'}
      secureTextEntry={type === 'password'}
      autoCapitalize={type === 'email' || type === 'password' ? 'none' : 'sentences'}
      autoCorrect={type === 'text' || type === 'multiline'}
      keyboardType={type === 'email' ? 'email-address' : type === 'phone' ? 'phone-pad' : type === 'number' ? 'decimal-pad' : 'default'}
      placeholderTextColor={colors['text-2']}
      style={[box, textStyle('body'), { color: colors.text }, type === 'multiline' && { minHeight: 112, paddingVertical: space[3], textAlignVertical: 'top' }]}
    />
  );
}
