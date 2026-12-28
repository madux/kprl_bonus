/** KachCare Assistant: same two steps as the web app. The question is saved, then answered. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Linking, Pressable, TextInput, View } from 'react-native';
import Animated, { FadeIn, useReducedMotion } from 'react-native-reanimated';

import { send } from '../api/client';
import type { AiChat, AiChats, AiMessage, AiSource, Id } from '../api/types';
import { Button, Card, Empty, ErrorState, Heading, Icon, Loaded, Row, Screen, Sheet, Skeleton, Stagger, T } from '../components/ui';
import { queryClient, useApi } from '../features/queries';
import { bullets, day } from '../lib/format';
import { useSession } from '../store/session';
import { motion, radius, space, textStyle, useColors } from '../theme';
import { useNav, useParams } from './shared';

const ANSWER_TIMEOUT = 110000; // the server waits up to 100 s for the answer
const REVEAL_MS = 1400;
const FEW_LEFT = 5;
const failed = (error: unknown) => Alert.alert('Not sent', (error as Error).message);

export const useAssistant = () => useSession((s) => (s.user ? !!s.user.assistant : !!s.config?.assistant));

/** "Ask KachCare Assistant", shown wherever the assistant is open to this customer. */
export function AskAssistant(from: { q?: string; productId?: Id; articleId?: Id }) {
  const nav = useNav();
  if (!useAssistant()) return null;
  return (
    <Card tone="info">
      <Row title="Ask KachCare Assistant" sub="Instant answers from KPRL guides" icon="sparkles" onPress={() => nav.go('Assistant', from)} />
    </Card>
  );
}

function Label() {
  const colors = useColors();
  return (
    <Card style={{ flexDirection: 'row', alignItems: 'center' }}>
      <Icon name="sparkles" size={18} color={colors['text-2']} />
      <T v="caption" style={{ flex: 1 }}>AI assistant — not a veterinarian. Answers come from KPRL-approved information.</T>
    </Card>
  );
}

function Composer({ left, busy, initial = '', onSend }: { left: number; busy: boolean; initial?: string; onSend: (text: string) => Promise<boolean> }) {
  const colors = useColors();
  const [text, setText] = useState(initial);
  const [sending, setSending] = useState(false);
  const ready = text.trim().length > 1 && !busy && !sending;
  return (
    <View style={{ gap: space[2] }}>
      <TextInput
        accessibilityLabel="Your question"
        placeholder="Ask a question"
        placeholderTextColor={colors['text-2']}
        multiline
        maxLength={1000}
        value={text}
        onChangeText={setText}
        style={[textStyle('body'), { minHeight: 56, maxHeight: 140, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, padding: space[3], color: colors.text }]}
      />
      <Button title="Send" icon="send" busy={sending} disabled={!ready} onPress={async () => {
        setSending(true);
        if (await onSend(text.trim())) setText('');
        setSending(false);
      }} />
      {left <= FEW_LEFT && <T v="caption" muted>{`${left} question${left === 1 ? '' : 's'} left today`}</T>}
    </View>
  );
}

const NothingLeft = ({ onVet }: { onVet: () => void }) => (
  <Card>
    <T>You&apos;ve asked all your questions for today. You can ask again tomorrow.</T>
    <Button title="Talk to a vet" onPress={onVet} />
  </Card>
);

/** Start: ask something new, or open an earlier chat. */
export function AssistantScreen() {
  const nav = useNav();
  const open = useAssistant();
  const { q, productId, articleId } = useParams<{ q?: string; productId?: Id; articleId?: Id }>();
  const chats = useApi<AiChats>('/assistant/chats', open);
  if (!open) return <Screen><Empty text="The assistant is not available yet. A KPRL vet can answer your question." action="Ask a vet" onAction={() => nav.go('CaseForm')} /></Screen>;
  return (
    <Screen onRefresh={() => chats.refetch()} refreshing={chats.isRefetching}>
      <Label />
      <T v="h2">What would you like to know?</T>
      <T muted>Say which animal it is, its age, how many are affected and since when. Don&apos;t write names, phone numbers or addresses.</T>
      <Loaded query={chats}>
        {(data) => (
          <>
            {data.left > 0 ? (
              <Composer left={data.left} busy={false} initial={q} onSend={async (text) => {
                try {
                  const chat = await send<AiChat>('POST', '/assistant/chats', { text, product_id: productId, article_id: articleId });
                  queryClient.setQueryData([`/assistant/chats/${chat.id}`], chat);
                  queryClient.invalidateQueries({ queryKey: ['/assistant/chats'] });
                  nav.replace('AssistantChat', { id: chat.id });
                  return true;
                } catch (error) {
                  failed(error);
                  return false;
                }
              }} />
            ) : <NothingLeft onVet={() => nav.go('CaseForm')} />}
            {data.items.length > 0 && <Heading>Earlier chats</Heading>}
            {data.items.map((c, i) => (
              <Stagger key={c.id} index={i}>
                <Card><Row title={c.title} sub={day(c.date)} icon="sparkles" onPress={() => nav.go('AssistantChat', { id: c.id })} /></Card>
              </Stagger>
            ))}
          </>
        )}
      </Loaded>
    </Screen>
  );
}

/** Words appear in turn; a screen reader and "reduce motion" get the whole text at once. */
function Reveal({ text, fresh, onDone }: { text: string; fresh: boolean; onDone: () => void }) {
  const words = text.match(/\S+\s*/g) ?? [];
  const still = useReducedMotion();
  const [shown, setShown] = useState(fresh && !still ? 0 : words.length);
  const total = words.length;
  useEffect(() => {
    if (shown >= total) {
      onDone();
      return;
    }
    const step = Math.max(1, Math.ceil((total * 40) / REVEAL_MS));
    const timer = setTimeout(() => setShown((n) => Math.min(total, n + step)), 40);
    return () => clearTimeout(timer);
  }, [shown, total, onDone]);
  return <View accessible accessibilityLabel={text}><T>{words.slice(0, shown).join('')}</T></View>;
}

function Answer({ message, fresh, onSource, onRate, onVet, busy }: {
  message: AiMessage; fresh: boolean; onSource: (s: AiSource) => void; onRate: (helpful: boolean) => void; onVet: () => void; busy: boolean;
}) {
  const colors = useColors();
  const still = useReducedMotion();
  const disclaimer = useSession((s) => s.config?.disclaimer);
  const [done, setDone] = useState(!fresh);
  const finish = useCallback(() => setDone(true), []);
  const thumb = (helpful: boolean) => (
    <Pressable accessibilityRole="button" accessibilityLabel={helpful ? 'Helpful' : 'Not helpful'} accessibilityState={{ selected: message.feedback === (helpful ? 'up' : 'down') }}
      onPress={() => onRate(helpful)} style={{ width: 48, height: 48, alignItems: 'center', justifyContent: 'center' }}>
      <Icon name={helpful ? 'thumbup' : 'thumbdown'} color={message.feedback === (helpful ? 'up' : 'down') ? colors.primary : colors['text-2']} />
    </Pressable>
  );
  return (
    <Card>
      <T v="overline" muted>AI assistant</T>
      <Reveal text={bullets(message.body)} fresh={fresh} onDone={finish} />
      {done && (
        <Animated.View entering={fresh && !still ? FadeIn.duration(motion.base) : undefined} style={{ gap: space[2] }}>
          {message.sources.filter((s) => s.kind === 'product' && s.section === 'dosage').map((s) => (
            <View key={s.quote} style={{ borderLeftWidth: 3, borderLeftColor: colors.primary, backgroundColor: colors['primary-tint'], borderRadius: radius.sm, padding: space[3] }}>
              <T v="caption" muted>{`From the label of ${s.title}`}</T>
              <T v="label">{s.quote}</T>
            </View>
          ))}
          {message.sources.map((s, i) => (
            <Stagger key={i} index={fresh ? i : 0}>
              <Row title={s.title} sub={s.label !== s.title ? s.label : null} icon={s.kind === 'product' ? 'shield' : 'file'} onPress={() => onSource(s)} />
            </Stagger>
          ))}
          <T v="caption" muted>{disclaimer}</T>
          <View style={{ flexDirection: 'row', alignItems: 'center' }}>
            {thumb(true)}
            {thumb(false)}
            <View style={{ flex: 1 }}><Button kind="secondary" title="Talk to a vet" icon="send" busy={busy} onPress={onVet} /></View>
          </View>
        </Animated.View>
      )}
    </Card>
  );
}

export function AssistantChatScreen() {
  const nav = useNav();
  const { id } = useParams<{ id: Id }>();
  const path = `/assistant/chats/${id}`;
  const query = useApi<AiChat>(path);
  const chat = query.data;
  const phone = useSession((s) => s.config?.support_phone);
  const [thinking, setThinking] = useState(false);
  const [problem, setProblem] = useState<unknown>(null);
  const [fresh, setFresh] = useState(0);
  const [source, setSource] = useState<AiSource | null>(null);
  const [handing, setHanding] = useState(false);
  const asked = useRef(0);
  const keep = useCallback((next: AiChat) => queryClient.setQueryData([path], next), [path]);

  const answer = useCallback(async () => {
    setThinking(true);
    setProblem(null);
    try {
      const next = await send<AiChat>('POST', `${path}/answer`, {}, { timeout: ANSWER_TIMEOUT });
      setFresh(next.messages[next.messages.length - 1].id);
      keep(next);
    } catch (error) {
      setProblem(error);
    }
    setThinking(false);
  }, [path, keep]);

  // once for each question, including one left unanswered when the app was closed
  const last = chat?.messages[chat.messages.length - 1];
  useEffect(() => {
    if (chat?.waiting && last && asked.current !== last.id) {
      asked.current = last.id;
      answer();
    }
  }, [chat?.waiting, last, answer]);

  const toVet = async () => {
    setHanding(true);
    try {
      nav.go('CaseForm', { draftId: (await send<{ case_id: Id }>('POST', `${path}/case`)).case_id });
    } catch (error) {
      failed(error);
    }
    setHanding(false);
  };
  const rate = async (message: AiMessage, helpful: boolean) => {
    try {
      const saved = await send<AiMessage>('POST', `/assistant/messages/${message.id}/feedback`, { helpful });
      const now = queryClient.getQueryData<AiChat>([path]);
      if (now) keep({ ...now, messages: now.messages.map((m) => (m.id === saved.id ? saved : m)) });
    } catch (error) {
      failed(error);
    }
  };

  return (
    <Screen footer={chat && chat.left > 0 && !thinking && !problem && !chat.waiting ? (
      <Composer left={chat.left} busy={thinking} onSend={async (text) => {
        try {
          keep(await send<AiChat>('POST', `${path}/messages`, { text }));
          return true;
        } catch (error) {
          failed(error);
          return false;
        }
      }} />
    ) : undefined}>
      <Label />
      <Loaded query={query}>
        {(c) => (
          <>
            {!!c.about && <T v="caption" muted>{`About ${c.about}`}</T>}
            {c.messages.map((m, i) => (
              <View key={m.id} style={{ gap: space[3] }}>
                {m.author === 'customer' && <Card tone="info" style={{ alignSelf: 'flex-end', maxWidth: '90%' }}><T>{m.body}</T></Card>}
                {m.emergency && (m.author === 'customer' || !c.messages[i - 1]?.emergency) && (
                  <View accessibilityRole="alert">
                    <Card tone="danger">
                      <T v="label">This may be an emergency</T>
                      <T>Call a vet now. Don&apos;t wait for an answer here.</T>
                      {!!phone && <Button kind="danger" title={`Call KPRL: ${phone}`} onPress={() => Linking.openURL(`tel:${phone}`)} />}
                      <Button kind="secondary" title="Send this to a vet" busy={handing} onPress={toVet} />
                    </Card>
                  </View>
                )}
                {m.author === 'assistant' && <Answer message={m} fresh={m.id === fresh} busy={handing} onSource={setSource} onRate={(v) => rate(m, v)} onVet={toVet} />}
              </View>
            ))}
            {thinking && <View accessibilityLiveRegion="polite" style={{ gap: space[2] }}><T muted>Looking through KPRL&apos;s guides…</T><Skeleton rows={1} /></View>}
            {!!problem && !thinking && <><ErrorState error={problem} onRetry={answer} /><Button kind="secondary" title="Talk to a vet" busy={handing} onPress={toVet} /></>}
            {c.left === 0 && !c.waiting && <NothingLeft onVet={toVet} />}
          </>
        )}
      </Loaded>
      <Sheet open={!!source} onClose={() => setSource(null)} title={source?.title ?? ''}>
        {source && (
          <>
            <T v="caption" muted>{source.label}</T>
            <Card tone="info"><T v="label">{source.quote}</T></Card>
            <T v="caption" muted>Approved by KPRL. The text is shown word for word.</T>
            {source.path && <Button kind="secondary" title="Open the full page" onPress={() => { const to = source.path; setSource(null); nav.open(to); }} />}
          </>
        )}
      </Sheet>
    </Screen>
  );
}
