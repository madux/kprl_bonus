/** Product centre and knowledge centre. */
import { FlashList } from '@shopify/flash-list';
import { useState } from 'react';
import { Alert, Linking, TextInput, View } from 'react-native';

import { send } from '../api/client';
import type { Article, ArticleCard, Id, Product, ProductCard } from '../api/types';
import { Button, Card, Chips, Empty, ErrorState, Heading, Loaded, Photo, Row, Screen, Skeleton, Stagger, T } from '../components/ui';
import { refreshAll, useApi, usePaged } from '../features/queries';
import { htmlToBlocks, naira } from '../lib/format';
import { useSession } from '../store/session';
import { radius, space, textStyle, useColors } from '../theme';
import { AskAssistant } from './assistant';
import { useNav, useParams } from './shared';
import { BuyBox } from './shop';

function Listing<C extends { id: Id }>({ base, empty, render }: { base: string; empty: string; render: (item: C) => React.ReactNode }) {
  const colors = useColors();
  const [text, setText] = useState('');
  const [query, setQuery] = useState('');
  const [saved, setSaved] = useState(false);
  const species = useSession((s) => s.config?.species) ?? [];
  const [kind, setKind] = useState(0);
  const params = [query && `q=${encodeURIComponent(query)}`, saved && 'saved=1', kind && `species=${kind}`].filter(Boolean).join('&');
  const list = usePaged<C>(`${base}?${params}`);
  return (
    <View style={{ flex: 1, backgroundColor: colors.bg }}>
      <FlashList
        data={list.items}
        keyExtractor={(item) => String(item.id)}
        contentContainerStyle={{ padding: space[4] }}
        onEndReached={list.more}
        onRefresh={() => list.refetch()}
        refreshing={list.isRefetching}
        keyboardShouldPersistTaps="handled"
        ListHeaderComponent={
          <View style={{ gap: space[3], marginBottom: space[3] }}>
            <TextInput
              accessibilityLabel="Search"
              placeholder="Search"
              placeholderTextColor={colors['text-2']}
              value={text}
              onChangeText={setText}
              onSubmitEditing={() => setQuery(text.trim())}
              returnKeyType="search"
              style={[textStyle('body'), { minHeight: 52, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, paddingHorizontal: space[4], color: colors.text }]}
            />
            <Chips value={saved ? 1 : 0} onChange={(v) => setSaved(v === 1)} options={[{ id: 0, label: 'All' }, { id: 1, label: 'Saved' }]} />
            <Chips value={kind} onChange={(v) => setKind(v === kind ? 0 : v)} options={species.map((s) => ({ id: s.id, label: s.name }))} />
          </View>
        }
        ListEmptyComponent={list.isPending ? <Skeleton /> : list.error ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : <><Empty text={empty} />{!!query && <AskAssistant q={query} />}</>}
        renderItem={({ item, index }) => (
          <Stagger index={index}>
            <Card style={{ marginBottom: space[2] }}>{render(item)}</Card>
          </Stagger>
        )}
      />
    </View>
  );
}

export function ProductsScreen() {
  const nav = useNav();
  return (
    <Listing<ProductCard>
      base="/products"
      empty="No products found."
      render={(p) => <Row title={p.name} sub={[p.price_kobo ? naira(p.price_kobo) : null, p.used_for ?? p.category_label].filter(Boolean).join(' · ')} photo={p.image_url} icon="shield" onPress={() => nav.go('Product', { id: p.id })} />}
    />
  );
}

export function LearnScreen() {
  const nav = useNav();
  return (
    <Listing<ArticleCard>
      base="/articles"
      empty="No articles found."
      render={(a) => <Row title={a.name} sub={[a.type_label, `${a.reading_minutes} min`].filter(Boolean).join(' · ')} photo={a.image_url} icon="file" onPress={() => nav.go('Article', { id: a.id })} />}
    />
  );
}

async function toggleSaved(field: 'product_id' | 'article_id', id: Id, saved: boolean) {
  try {
    await send(saved ? 'DELETE' : 'POST', '/me/saved', { [field]: id });
    refreshAll();
  } catch (error) {
    Alert.alert('Not saved', (error as Error).message);
  }
}

export function ProductScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const disclaimer = useSession((s) => s.config?.disclaimer);
  const server = useSession((s) => s.server);
  const query = useApi<Product>(`/products/${id}`);
  return (
    <Screen>
      <Loaded query={query}>
        {(p) => p.withdrawn ? <Empty text={`${p.name} is no longer available.`} /> : (
          <>
            <Photo path={p.image_url} height={220} />
            <T v="h1">{p.name}</T>
            <T muted>{[p.category_label, ...p.species].filter(Boolean).join(' · ')}</T>
            {!!p.shop && <BuyBox key={p.id} shop={p.shop} />}
            {([['Used for', p.indications], ['Dosage', p.dosage], ['Precautions', p.precautions]] as const).map(([label, value]) =>
              value ? <View key={label} style={{ gap: space[2] }}><Heading>{label}</Heading><Card><T>{value}</T></Card></View> : null,
            )}
            {!!p.doses?.length && (
              <Card>{p.doses.map((d, i) => <T key={i}>{`${d.species}: ${[d.dose, d.route, d.duration].filter(Boolean).join(' · ')}`}</T>)}</Card>
            )}
            {p.leaflet && <Button kind="secondary" title="Open leaflet" icon="file" onPress={() => Linking.openURL(`${server}${p.leaflet!.url}`)} />}
            <Button kind="secondary" title={p.saved ? 'Remove from saved' : 'Save product'} icon="bookmark" onPress={() => toggleSaved('product_id', p.id, p.saved)} />
            {!p.shop && <Button kind="secondary" title="Where to buy" icon="building" onPress={() => nav.go('Distributors')} />}
            <AskAssistant productId={p.id} />
            <Button title="Ask a vet about this" onPress={() => nav.go('CaseForm', { productId: p.id })} />
            {p.articles.map((a) => <Card key={a.id}><Row title={a.name} icon="file" onPress={() => nav.go('Article', { id: a.id })} /></Card>)}
            <T v="caption" muted>{disclaimer}</T>
          </>
        )}
      </Loaded>
    </Screen>
  );
}

export function ArticleScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const query = useApi<Article>(`/articles/${id}`);
  const disclaimer = useSession((s) => s.config?.disclaimer);
  const [answered, setAnswered] = useState(false);
  return (
    <Screen>
      <Loaded query={query}>
        {(a) => (
          <>
            {!!a.image_url && <Photo path={a.image_url} height={200} />}
            <T v="h1">{a.name}</T>
            <T muted>{[a.type_label, `${a.reading_minutes} min read`].filter(Boolean).join(' · ')}</T>
            {htmlToBlocks(a.body).map((block, i) => <T key={i} v={block.heading ? 'h3' : 'body'}>{block.text}</T>)}
            {a.video && <Button kind="secondary" title={`Watch video${a.video.size_mb ? ` (about ${a.video.size_mb} MB)` : ''}`} onPress={() => Linking.openURL(a.video!.url)} />}
            <Button kind="secondary" title={a.saved ? 'Remove from saved' : 'Save article'} icon="bookmark" onPress={() => toggleSaved('article_id', a.id, a.saved)} />
            {a.products.map((p) => <Card key={p.id}><Row title={p.name} photo={p.image_url} icon="shield" onPress={() => nav.go('Product', { id: p.id })} /></Card>)}
            {answered ? <T muted>Thank you.</T> : (
              <Card>
                <T v="label">Was this helpful?</T>
                <Chips value={null} options={[{ id: 'yes', label: 'Yes' }, { id: 'no', label: 'No' }]} onChange={(v) => {
                  setAnswered(true);
                  send('POST', `/articles/${a.id}/feedback`, { helpful: v === 'yes' }).catch(() => setAnswered(false));
                }} />
              </Card>
            )}
            <AskAssistant articleId={a.id} />
            <T v="caption" muted>{disclaimer}</T>
          </>
        )}
      </Loaded>
    </Screen>
  );
}
