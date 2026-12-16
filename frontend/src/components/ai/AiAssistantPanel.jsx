import { useCallback, useEffect, useMemo, useState } from 'react';
import { Bot, MessageSquarePlus, Send, Trash2 } from 'lucide-react';
import {
  confirmAiAction,
  createConversation,
  deleteConversation,
  getConversation,
  listConversations,
  rejectAiAction,
  sendConversationMessage,
} from '../../api/aiApi.js';
import { ROLES } from '../../utils/permissions.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';
import Card from '../ui/Card.jsx';
import ErrorBanner from '../ui/ErrorBanner.jsx';
import LoadingSpinner from '../ui/LoadingSpinner.jsx';
import ActionProposalCard from './ActionProposalCard.jsx';
import StructuredToolResults from './StructuredToolResults.jsx';

const MAX_MESSAGE_CHARS = 1500;

function getSuggestedPrompts(role) {
  if (role === ROLES.PLAYER) {
    return [
      'Show my batting, bowling, and attendance stats',
      'What upcoming matches does my team have?',
      'List recent training sessions',
    ];
  }
  if (role === ROLES.COACH) {
    return [
      'Summarize team performance and top run scorers',
      'Show upcoming training sessions',
      'Check venue availability for training tomorrow',
    ];
  }
  return [
    'Give me our team analytics overview and top performers',
    'List upcoming matches and active squad players',
    'Check availability and prepare a T20 match proposal',
  ];
}

export default function AiAssistantPanel({ teamId, teamName, user }) {
  const [conversations, setConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState('');
  const [messages, setMessages] = useState([]);
  const [actions, setActions] = useState([]);
  const [inputText, setInputText] = useState('');

  const [loadingList, setLoadingList] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [sending, setSending] = useState(false);
  const [busyActionId, setBusyActionId] = useState('');
  const [error, setError] = useState(null);

  const userTimezone = useMemo(
    () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
    [],
  );
  const suggestedPrompts = useMemo(() => getSuggestedPrompts(user?.role), [user?.role]);
  const canConfirmActions = [ROLES.ADMIN, ROLES.MANAGER, ROLES.COACH].includes(user?.role);

  const loadConversationDetail = useCallback(async (convId) => {
    if (!convId) {
      setMessages([]);
      setActions([]);
      return;
    }
    setLoadingDetail(true);
    setError(null);
    try {
      const detail = await getConversation(convId);
      setMessages(detail?.messages || []);
      setActions(detail?.actions || []);
    } catch (err) {
      setError(err);
    } finally {
      setLoadingDetail(false);
    }
  }, []);

  const loadConversations = useCallback(
    async (selectId = null) => {
      if (!teamId) return;
      setLoadingList(true);
      try {
        const items = await listConversations(teamId);
        setConversations(items);
        const targetId =
          selectId && items.some((c) => c.conversation_id === selectId)
            ? selectId
            : items[0]?.conversation_id || '';
        setActiveConversationId(targetId);
        if (targetId) {
          await loadConversationDetail(targetId);
        } else {
          setMessages([]);
          setActions([]);
        }
      } catch (err) {
        setError(err);
        setConversations([]);
        setActiveConversationId('');
        setMessages([]);
        setActions([]);
      } finally {
        setLoadingList(false);
      }
    },
    [teamId, loadConversationDetail],
  );

  useEffect(() => {
    setActiveConversationId('');
    setMessages([]);
    setActions([]);
    setError(null);
    loadConversations();
  }, [teamId, loadConversations]);

  const handleSelectConversation = async (nextId) => {
    setActiveConversationId(nextId);
    await loadConversationDetail(nextId);
  };

  const handleNewConversation = async () => {
    if (!teamId || sending) return;
    setError(null);
    try {
      const created = await createConversation({
        team_id: teamId,
        title: `${teamName || 'Cricket'} Chat`,
        timezone: userTimezone,
      });
      setConversations((prev) => [created, ...prev]);
      setActiveConversationId(created.conversation_id);
      setMessages([]);
      setActions([]);
    } catch (err) {
      setError(err);
    }
  };

  const handleDeleteConversation = async () => {
    if (!activeConversationId || sending) return;
    setError(null);
    try {
      await deleteConversation(activeConversationId);
      await loadConversations();
    } catch (err) {
      setError(err);
    }
  };

  const handleSend = async (e) => {
    e.preventDefault();
    const trimmed = inputText.trim();
    if (!trimmed || !teamId || sending) return;

    setSending(true);
    setError(null);
    try {
      let targetConvId = activeConversationId;
      if (!targetConvId) {
        const created = await createConversation({
          team_id: teamId,
          title: trimmed.slice(0, 60),
          timezone: userTimezone,
        });
        targetConvId = created.conversation_id;
        setConversations((prev) => [created, ...prev]);
        setActiveConversationId(targetConvId);
      }

      const turn = await sendConversationMessage(targetConvId, trimmed);
      setInputText('');
      setMessages((prev) => [...prev, turn.user_message, turn.assistant_message]);
      if (turn.pending_action) {
        setActions((prev) => [turn.pending_action, ...prev]);
      }
    } catch (err) {
      setError(err);
    } finally {
      setSending(false);
    }
  };

  const handleActionDecision = async (actionId, decision) => {
    if (busyActionId) return;
    setBusyActionId(actionId);
    setError(null);
    try {
      const outcome =
        decision === 'confirm'
          ? await confirmAiAction(actionId)
          : await rejectAiAction(actionId);
      setActions((prev) =>
        prev.map((a) => (a.action_id === actionId ? outcome.action : a)),
      );
      if (outcome.system_message) {
        setMessages((prev) => [...prev, outcome.system_message]);
      }
    } catch (err) {
      setError(err);
      if (activeConversationId) {
        await loadConversationDetail(activeConversationId);
      }
    } finally {
      setBusyActionId('');
    }
  };

  const actionsById = useMemo(() => {
    const map = new Map();
    actions.forEach((a) => map.set(a.action_id, a));
    return map;
  }, [actions]);

  return (
    <Card
      title="AI Cricket Assistant"
      actions={
        <div className="row-wrap">
          <Badge variant="info">
            <Bot size={13} /> ADK + Gemini
          </Badge>
          <Button variant="secondary" size="sm" onClick={handleNewConversation} disabled={sending}>
            <MessageSquarePlus size={14} /> New Chat
          </Button>
          {activeConversationId && (
            <Button variant="danger" size="sm" onClick={handleDeleteConversation} disabled={sending}>
              <Trash2 size={14} /> Delete
            </Button>
          )}
        </div>
      }
    >
      <div className="stack">
        {conversations.length > 0 && (
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <label htmlFor="ai-conversation-select" className="muted" style={{ fontSize: '0.85rem' }}>
              Conversation History
            </label>
            <select
              id="ai-conversation-select"
              className="form-select"
              style={{ maxWidth: 360 }}
              value={activeConversationId}
              onChange={(e) => handleSelectConversation(e.target.value)}
              disabled={sending || loadingDetail}
            >
              {conversations.map((conv) => (
                <option key={conv.conversation_id} value={conv.conversation_id}>
                  {conv.title}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="row-wrap" style={{ gap: 'var(--space-2)' }}>
          {suggestedPrompts.map((prompt) => (
            <Button
              key={prompt}
              type="button"
              variant="secondary"
              size="sm"
              disabled={sending}
              onClick={() => setInputText(prompt)}
            >
              {prompt}
            </Button>
          ))}
        </div>

        {error && (
          <ErrorBanner
            error={error}
            pendingPhase="Phase 5"
            pendingFeature="Google ADK Cricket Assistant"
          />
        )}

        {(loadingList || loadingDetail) && <LoadingSpinner label="Loading conversation..." />}

        <div
          style={{
            border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)',
            padding: 'var(--space-3)',
            minHeight: 220,
            maxHeight: 420,
            overflowY: 'auto',
            background: 'var(--color-surface-muted)',
          }}
        >
          {messages.length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              Ask {teamName || 'your team'}'s cricket assistant for live stats, roster availability,
              upcoming fixtures, or schedule proposals.
            </p>
          ) : (
            <div className="stack" style={{ gap: 'var(--space-3)' }}>
              {messages.map((msg) => {
                const linkedAction = msg.action_id ? actionsById.get(msg.action_id) : null;
                return (
                  <div
                    key={msg.message_id}
                    style={{
                      padding: 'var(--space-2) var(--space-3)',
                      borderRadius: 'var(--radius-md)',
                      background:
                        msg.role === 'user'
                          ? 'var(--color-primary-soft, #eef2ff)'
                          : 'var(--color-surface)',
                      border: '1px solid var(--color-border)',
                    }}
                  >
                    <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 4 }}>
                      <strong style={{ fontSize: '0.78rem', textTransform: 'uppercase' }}>
                        {msg.role === 'user' ? 'You' : msg.role === 'system' ? 'System' : 'TeamPulse AI'}
                      </strong>
                    </div>
                    <div style={{ whiteSpace: 'pre-wrap' }}>{msg.content}</div>
                    {msg.structured_data?.tool_results && (
                      <StructuredToolResults toolResults={msg.structured_data.tool_results} />
                    )}
                    {linkedAction && msg.role === 'assistant' && (
                      <ActionProposalCard
                        action={linkedAction}
                        busyActionId={busyActionId}
                        canResolve={canConfirmActions}
                        onConfirm={(id) => handleActionDecision(id, 'confirm')}
                        onReject={(id) => handleActionDecision(id, 'reject')}
                      />
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <form onSubmit={handleSend} className="stack">
          <textarea
            aria-label="Ask TeamPulse AI assistant"
            className="form-textarea"
            rows="3"
            maxLength={MAX_MESSAGE_CHARS}
            placeholder="Ask about player stats, team analytics, matches, training, or scheduling..."
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            disabled={sending}
          />
          <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
            <span className="muted" style={{ fontSize: '0.78rem' }}>
              Timezone: {userTimezone} • {inputText.length}/{MAX_MESSAGE_CHARS}
            </span>
            <Button type="submit" disabled={!inputText.trim() || !teamId || sending}>
              <Send size={15} />
              {sending ? 'Thinking...' : 'Send Message'}
            </Button>
          </div>
        </form>
      </div>
    </Card>
  );
}
