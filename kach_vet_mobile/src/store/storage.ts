import Storage from 'expo-sqlite/kv-store';

/** Everything on the device is namespaced `kach_vet_`. The token lives in secure storage, not here. */
export async function load<T>(key: string, fallback: T): Promise<T> {
  const raw = await Storage.getItem(`kach_vet_${key}`);
  if (!raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export async function save(key: string, value: unknown): Promise<void> {
  await Storage.setItem(`kach_vet_${key}`, JSON.stringify(value));
}

export async function remove(prefix: string): Promise<void> {
  const keys = await Storage.getAllKeys();
  await Promise.all(keys.filter((k) => k.startsWith(`kach_vet_${prefix}`)).map((k) => Storage.removeItem(k)));
}
