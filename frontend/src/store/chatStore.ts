import { create } from 'zustand';
import { ApiError, messagesApi, sessionsApi } from '../api/client';
import {
  clearStreamCheckpoint,
  getStreamCheckpoint,
  startResumableMessageStream,
} from '../api/sse';
import type {
  AllowedModel,
  AllowedReasoningEffort,
  MessageResponse,
  SessionResponse,
} from '../types/api';

// Map: messageId -> { artifactIndex -> stateJson }
export type ArtifactStatesByMessage = Record<string, Record<number, Record<string, unknown>>>;

export interface ActiveStreamEntry {
  sessionId: string;
  messageId: string;
  controller: AbortController;
}

export interface ChatState {
  sessions: SessionResponse[];
  searchQuery: string;
  activeSessionId: string | null;
  messagesBySession: Record<string, MessageResponse[]>;
  artifactStatesByMessage: ArtifactStatesByMessage;
  activeStreams: Record<string, ActiveStreamEntry>;

  model: AllowedModel;
  thinkingEnabled: boolean;
  reasoningEffort: AllowedReasoningEffort;

  isLoadingSessions: boolean;
  isLoadingMessages: boolean;
  isSending: boolean;
  error: string | null;

  clearError: () => void;
  setSearchQuery: (q: string) => void;
  setModel: (model: AllowedModel) => Promise<void>;
  setThinkingEnabled: (enabled: boolean) => Promise<void>;
  setReasoningEffort: (effort: AllowedReasoningEffort) => Promise<void>;
  syncDefaultsFromUser: (defaults: {
    model?: AllowedModel;
    thinking?: boolean;
    reasoningEffort?: AllowedReasoningEffort;
  }) => void;

  fetchSessions: (q?: string) => Promise<void>;
  createSession: (title?: string) => Promise<SessionResponse>;
  selectSession: (sessionId: string) => Promise<void>;
  startNewChatDraft: () => void;
  renameSession: (sessionId: string, title: string) => Promise<void>;
  deleteSession: (sessionId: string) => Promise<void>;

  sendMessage: (content: string, attachmentIds?: string[]) => Promise<void>;
  resumeStreamingIfNeeded: (sessionId: string) => void;
  stopGeneration: (messageId?: string) => Promise<void>;
  regenerateMessage: (messageId: string) => Promise<void>;
  editAndResend: (messageId: string, content: string, attachmentIds?: string[]) => Promise<void>;
  saveArtifactState: (
    messageId: string,
    artifactIndex: number,
    stateJson: Record<string, unknown>,
  ) => Promise<void>;

  disconnectAllStreams: () => void;
  reset: () => void;
}

function updateMessageInList(
  messages: MessageResponse[],
  messageId: string,
  updater: (msg: MessageResponse) => MessageResponse,
): MessageResponse[] {
  let changed = false;
  const next = messages.map((msg) => {
    if (msg.id !== messageId) return msg;
    changed = true;
    return updater(msg);
  });
  return changed ? next : messages;
}

export const useChatStore = create<ChatState>((set, get) => {
  const attachStream = (sessionId: string, assistantMsg: MessageResponse) => {
    const messageId = assistantMsg.id;
    const existing = get().activeStreams[messageId];
    if (existing) {
      return;
    }

    // Hydrate from sessionStorage checkpoint if it is ahead of DB flush
    const checkpoint = getStreamCheckpoint(messageId);
    if (checkpoint) {
      set((state) => {
        const list = state.messagesBySession[sessionId] ?? [];
        return {
          messagesBySession: {
            ...state.messagesBySession,
            [sessionId]: updateMessageInList(list, messageId, (m) => ({
              ...m,
              content:
                checkpoint.content.length >= m.content.length ? checkpoint.content : m.content,
              reasoning_content:
                checkpoint.reasoning_content.length >= m.reasoning_content.length
                  ? checkpoint.reasoning_content
                  : m.reasoning_content,
            })),
          },
        };
      });
    }

    const controller = startResumableMessageStream({
      messageId,
      initialContent: assistantMsg.content,
      initialReasoning: assistantMsg.reasoning_content,
      callbacks: {
        onDeltaBatch: ({ contentDelta, reasoningDelta, resetBeforeApply }) => {
          set((state) => {
            const list = state.messagesBySession[sessionId] ?? [];
            return {
              messagesBySession: {
                ...state.messagesBySession,
                [sessionId]: updateMessageInList(list, messageId, (m) => {
                  const baseContent = resetBeforeApply ? '' : m.content;
                  const baseReasoning = resetBeforeApply ? '' : m.reasoning_content;
                  return {
                    ...m,
                    status: 'streaming',
                    content: baseContent + contentDelta,
                    reasoning_content: baseReasoning + reasoningDelta,
                  };
                }),
              },
            };
          });
        },

        onSnapshot: (snapshot) => {
          set((state) => {
            const list = state.messagesBySession[sessionId] ?? [];
            return {
              messagesBySession: {
                ...state.messagesBySession,
                [sessionId]: updateMessageInList(list, messageId, (m) => ({
                  ...m,
                  content: snapshot.content,
                  reasoning_content: snapshot.reasoning_content,
                  status: snapshot.status,
                  error_message: snapshot.error_message,
                  token_usage: snapshot.token_usage,
                  tool_calls: snapshot.tool_calls,
                  tool_results: snapshot.tool_results,
                })),
              },
            };
          });
        },


        onToolCall: (payload) => {
          const data = payload as { tool_call?: Record<string, unknown> } | Record<string, unknown>;
          const call = (data as { tool_call?: Record<string, unknown> }).tool_call ?? data;
          if (!call || typeof call !== 'object') return;
          const id = String((call as { id?: string }).id || '');
          set((state) => {
            const list = state.messagesBySession[sessionId] ?? [];
            return {
              messagesBySession: {
                ...state.messagesBySession,
                [sessionId]: updateMessageInList(list, messageId, (m) => {
                  const prev = m.tool_calls ? [...m.tool_calls] : [];
                  const idx = prev.findIndex((c) => c.id === id);
                  const nextCall = {
                    id,
                    name: String((call as { name?: string }).name || ''),
                    arguments: (call as { arguments?: string }).arguments ?? '',
                    round: (call as { round?: number }).round,
                    status: String((call as { status?: string }).status || 'running'),
                  };
                  if (idx >= 0) prev[idx] = { ...prev[idx], ...nextCall };
                  else prev.push(nextCall);
                  return { ...m, status: 'streaming', tool_calls: prev };
                }),
              },
            };
          });
        },

        onToolResult: (payload) => {
          const data = payload as { tool_result?: Record<string, unknown> };
          const result = data.tool_result ?? (payload as Record<string, unknown>);
          if (!result || typeof result !== 'object') return;
          const toolCallId = String(
            (result as { tool_call_id?: string }).tool_call_id ||
              (result as { id?: string }).id ||
              '',
          );
          set((state) => {
            const list = state.messagesBySession[sessionId] ?? [];
            return {
              messagesBySession: {
                ...state.messagesBySession,
                [sessionId]: updateMessageInList(list, messageId, (m) => {
                  const prevResults = m.tool_results ? [...m.tool_results] : [];
                  // Replays (reconnect without a checkpoint, duplicate delivery) must not
                  // duplicate a step: replace an existing result for the same call id.
                  const existing = toolCallId
                    ? prevResults.findIndex(
                        (r) => String(r.tool_call_id || r.id || '') === toolCallId,
                      )
                    : -1;
                  if (existing >= 0) prevResults[existing] = result as never;
                  else prevResults.push(result as never);
                  const prevCalls = m.tool_calls ? [...m.tool_calls] : [];
                  const idx = prevCalls.findIndex((c) => c.id === toolCallId);
                  if (idx >= 0) {
                    prevCalls[idx] = {
                      ...prevCalls[idx],
                      status: (result as { ok?: boolean }).ok ? 'ok' : 'error',
                    };
                  }
                  return {
                    ...m,
                    status: 'streaming',
                    tool_calls: prevCalls,
                    tool_results: prevResults,
                  };
                }),
              },
            };
          });
        },

        onDone: (payload) => {
          set((state) => {
            const list = state.messagesBySession[sessionId] ?? [];
            const nextStreams = { ...state.activeStreams };
            delete nextStreams[messageId];
            return {
              activeStreams: nextStreams,
              messagesBySession: {
                ...state.messagesBySession,
                [sessionId]: updateMessageInList(list, messageId, (m) => ({
                  ...m,
                  status: 'completed',
                  token_usage: payload.usage ?? m.token_usage,
                  content: payload.content ?? m.content,
                  // The done event carries the final tool records; use them when present so a
                  // client that missed intermediate tool events still shows every step.
                  tool_calls: payload.tool_calls ?? m.tool_calls,
                  tool_results: payload.tool_results ?? m.tool_results,
                })),
              },
            };
          });
          // Refresh sessions list in background to pick up auto-generated session title
          void get().fetchSessions(get().searchQuery);
        },

        onCanceled: () => {
          set((state) => {
            const list = state.messagesBySession[sessionId] ?? [];
            const nextStreams = { ...state.activeStreams };
            delete nextStreams[messageId];
            return {
              activeStreams: nextStreams,
              messagesBySession: {
                ...state.messagesBySession,
                [sessionId]: updateMessageInList(list, messageId, (m) => ({
                  ...m,
                  status: 'canceled',
                })),
              },
            };
          });
        },

        onError: (payload) => {
          set((state) => {
            const list = state.messagesBySession[sessionId] ?? [];
            const nextStreams = { ...state.activeStreams };
            delete nextStreams[messageId];
            return {
              activeStreams: nextStreams,
              messagesBySession: {
                ...state.messagesBySession,
                [sessionId]: updateMessageInList(list, messageId, (m) => ({
                  ...m,
                  status: 'error',
                  error_message: payload.message || '生成失败',
                })),
              },
            };
          });
        },

        onClose: () => {
          set((state) => {
            if (!state.activeStreams[messageId]) return state;
            const nextStreams = { ...state.activeStreams };
            delete nextStreams[messageId];
            return { activeStreams: nextStreams };
          });
        },
      },
    });

    set((state) => ({
      activeStreams: {
        ...state.activeStreams,
        [messageId]: { sessionId, messageId, controller },
      },
    }));
  };

  return {
    sessions: [],
    searchQuery: '',
    activeSessionId: null,
    messagesBySession: {},
    artifactStatesByMessage: {},
    activeStreams: {},

    model: 'deepseek-flash',
    thinkingEnabled: false,
    reasoningEffort: 'high',

    isLoadingSessions: false,
    isLoadingMessages: false,
    isSending: false,
    error: null,

    clearError: () => set({ error: null }),

    setSearchQuery: (q) => {
      set({ searchQuery: q });
      void get().fetchSessions(q);
    },

    syncDefaultsFromUser: ({ model, thinking, reasoningEffort }) => {
      const state = get();
      if (state.activeSessionId) return;
      set({
        model: model ?? state.model,
        thinkingEnabled: thinking ?? state.thinkingEnabled,
        reasoningEffort: reasoningEffort ?? state.reasoningEffort,
      });
    },

    setModel: async (model) => {
      set({ model });
      const sessionId = get().activeSessionId;
      if (sessionId) {
        try {
          const updated = await sessionsApi.update(sessionId, { model });
          set((state) => ({
            sessions: state.sessions.map((s) => (s.id === sessionId ? updated : s)),
          }));
        } catch {
          // Keep local value; will be sent with next message
        }
      }
    },

    setThinkingEnabled: async (thinkingEnabled) => {
      set({ thinkingEnabled });
      const sessionId = get().activeSessionId;
      if (sessionId) {
        try {
          const updated = await sessionsApi.update(sessionId, {
            thinking_enabled: thinkingEnabled,
          });
          set((state) => ({
            sessions: state.sessions.map((s) => (s.id === sessionId ? updated : s)),
          }));
        } catch {
          // Keep local value
        }
      }
    },

    setReasoningEffort: async (reasoningEffort) => {
      set({ reasoningEffort });
      const sessionId = get().activeSessionId;
      if (sessionId) {
        try {
          const updated = await sessionsApi.update(sessionId, {
            reasoning_effort: reasoningEffort,
          });
          set((state) => ({
            sessions: state.sessions.map((s) => (s.id === sessionId ? updated : s)),
          }));
        } catch {
          // Keep local value
        }
      }
    },

    fetchSessions: async (q) => {
      set({ isLoadingSessions: true });
      try {
        const query = q !== undefined ? q : get().searchQuery;
        const sessions = await sessionsApi.list(query);
        set({ sessions, isLoadingSessions: false });
      } catch (err) {
        set({
          isLoadingSessions: false,
          error: err instanceof ApiError ? err.detail : '加载对话列表失败',
        });
      }
    },

    createSession: async (title = '新对话') => {
      const { model, thinkingEnabled, reasoningEffort } = get();
      const created = await sessionsApi.create({
        title,
        model,
        thinking_enabled: thinkingEnabled,
        reasoning_effort: reasoningEffort,
      });
      set((state) => ({
        sessions: [created, ...state.sessions.filter((s) => s.id !== created.id)],
        activeSessionId: created.id,
        messagesBySession: {
          ...state.messagesBySession,
          [created.id]: [],
        },
        model: created.model,
        thinkingEnabled: created.thinking_enabled,
        reasoningEffort: created.reasoning_effort,
      }));
      return created;
    },

    selectSession: async (sessionId) => {
      set({ activeSessionId: sessionId, isLoadingMessages: true, error: null });
      try {
        const detail = await sessionsApi.get(sessionId);
        const artifactMap: ArtifactStatesByMessage = { ...get().artifactStatesByMessage };
        for (const art of detail.artifact_states) {
          if (!artifactMap[art.message_id]) {
            artifactMap[art.message_id] = {};
          }
          artifactMap[art.message_id][art.artifact_index] = art.state_json;
        }

        set((state) => ({
          activeSessionId: detail.id,
          model: detail.model,
          thinkingEnabled: detail.thinking_enabled,
          reasoningEffort: detail.reasoning_effort,
          isLoadingMessages: false,
          sessions: state.sessions.some((s) => s.id === detail.id)
            ? state.sessions.map((s) => (s.id === detail.id ? { ...s, ...detail } : s))
            : [detail, ...state.sessions],
          messagesBySession: {
            ...state.messagesBySession,
            [detail.id]: detail.messages,
          },
          artifactStatesByMessage: artifactMap,
        }));

        get().resumeStreamingIfNeeded(detail.id);
      } catch (err) {
        set({
          isLoadingMessages: false,
          error: err instanceof ApiError ? err.detail : '加载对话失败',
        });
      }
    },

    startNewChatDraft: () => {
      set({ activeSessionId: null, error: null });
    },

    renameSession: async (sessionId, title) => {
      const trimmed = title.trim();
      if (!trimmed) return;
      const updated = await sessionsApi.update(sessionId, { title: trimmed });
      set((state) => ({
        sessions: state.sessions.map((s) => (s.id === sessionId ? updated : s)),
      }));
    },

    deleteSession: async (sessionId) => {
      // Disconnect any active streams for this session
      const streams = get().activeStreams;
      for (const entry of Object.values(streams)) {
        if (entry.sessionId === sessionId) {
          entry.controller.abort();
          clearStreamCheckpoint(entry.messageId);
        }
      }

      await sessionsApi.delete(sessionId);

      set((state) => {
        const nextSessions = state.sessions.filter((s) => s.id !== sessionId);
        const nextMessages = { ...state.messagesBySession };
        delete nextMessages[sessionId];
        const nextStreams = { ...state.activeStreams };
        for (const [mid, entry] of Object.entries(nextStreams)) {
          if (entry.sessionId === sessionId) {
            delete nextStreams[mid];
          }
        }
        return {
          sessions: nextSessions,
          messagesBySession: nextMessages,
          activeStreams: nextStreams,
          activeSessionId: state.activeSessionId === sessionId ? null : state.activeSessionId,
        };
      });
    },

    sendMessage: async (content, attachmentIds = []) => {
      const trimmed = content.trim();
      if (!trimmed && attachmentIds.length === 0) return;

      set({ isSending: true, error: null });
      try {
        let sessionId = get().activeSessionId;
        if (!sessionId) {
          const created = await get().createSession('新对话');
          sessionId = created.id;
        }

        const { model, thinkingEnabled, reasoningEffort } = get();
        const pair = await messagesApi.create(sessionId, {
          content,
          attachment_ids: attachmentIds,
          model,
          thinking_enabled: thinkingEnabled,
          reasoning_effort: reasoningEffort,
        });

        set((state) => {
          const existing = state.messagesBySession[sessionId!] ?? [];
          return {
            isSending: false,
            messagesBySession: {
              ...state.messagesBySession,
              [sessionId!]: [...existing, pair.user_message, pair.assistant_message],
            },
          };
        });

        attachStream(sessionId, pair.assistant_message);
      } catch (err) {
        set({
          isSending: false,
          error: err instanceof ApiError ? err.detail : '发送消息失败',
        });
        throw err;
      }
    },

    resumeStreamingIfNeeded: (sessionId) => {
      const messages = get().messagesBySession[sessionId] ?? [];
      if (messages.length === 0) return;
      const latest = messages[messages.length - 1];
      if (latest && latest.role === 'assistant' && latest.status === 'streaming') {
        attachStream(sessionId, latest);
      }
    },

    stopGeneration: async (messageId) => {
      let targetId = messageId;
      if (!targetId) {
        const activeSessionId = get().activeSessionId;
        if (!activeSessionId) return;
        const msgs = get().messagesBySession[activeSessionId] ?? [];
        const streamingMsg = [...msgs]
          .reverse()
          .find((m) => m.role === 'assistant' && m.status === 'streaming');
        targetId = streamingMsg?.id;
      }
      if (!targetId) return;

      try {
        await messagesApi.stop(targetId);
      } catch (err) {
        set({ error: err instanceof ApiError ? err.detail : '停止生成失败' });
      }
    },

    regenerateMessage: async (messageId) => {
      const sessionId = get().activeSessionId;
      if (!sessionId) return;

      set({ isSending: true, error: null });
      try {
        const { model, thinkingEnabled, reasoningEffort } = get();
        const pair = await messagesApi.regenerate(messageId, {
          model,
          thinking_enabled: thinkingEnabled,
          reasoning_effort: reasoningEffort,
        });

        set((state) => {
          const current = state.messagesBySession[sessionId] ?? [];
          const userIdx = current.findIndex((m) => m.id === pair.user_message.id);
          const kept = userIdx >= 0 ? current.slice(0, userIdx + 1) : current;
          // Abort any old streams in this session
          for (const entry of Object.values(state.activeStreams)) {
            if (entry.sessionId === sessionId) {
              entry.controller.abort();
            }
          }
          return {
            isSending: false,
            messagesBySession: {
              ...state.messagesBySession,
              [sessionId]: [...kept, pair.assistant_message],
            },
          };
        });

        attachStream(sessionId, pair.assistant_message);
      } catch (err) {
        set({
          isSending: false,
          error: err instanceof ApiError ? err.detail : '重新生成失败',
        });
      }
    },

    editAndResend: async (messageId, content, attachmentIds) => {
      const sessionId = get().activeSessionId;
      if (!sessionId) return;

      set({ isSending: true, error: null });
      try {
        const { model, thinkingEnabled, reasoningEffort } = get();
        const pair = await messagesApi.editAndResend(messageId, {
          content,
          attachment_ids: attachmentIds ?? null,
          model,
          thinking_enabled: thinkingEnabled,
          reasoning_effort: reasoningEffort,
        });

        set((state) => {
          const current = state.messagesBySession[sessionId] ?? [];
          const userIdx = current.findIndex((m) => m.id === messageId);
          const prefix = userIdx >= 0 ? current.slice(0, userIdx) : current;
          for (const entry of Object.values(state.activeStreams)) {
            if (entry.sessionId === sessionId) {
              entry.controller.abort();
            }
          }
          return {
            isSending: false,
            messagesBySession: {
              ...state.messagesBySession,
              [sessionId]: [...prefix, pair.user_message, pair.assistant_message],
            },
          };
        });

        attachStream(sessionId, pair.assistant_message);
      } catch (err) {
        set({
          isSending: false,
          error: err instanceof ApiError ? err.detail : '编辑重发失败',
        });
      }
    },

    saveArtifactState: async (messageId, artifactIndex, stateJson) => {
      // Optimistically update local store
      set((state) => ({
        artifactStatesByMessage: {
          ...state.artifactStatesByMessage,
          [messageId]: {
            ...(state.artifactStatesByMessage[messageId] ?? {}),
            [artifactIndex]: stateJson,
          },
        },
      }));

      await messagesApi.saveArtifactState(messageId, {
        artifact_index: artifactIndex,
        state_json: stateJson,
      });
    },

    disconnectAllStreams: () => {
      const streams = get().activeStreams;
      for (const entry of Object.values(streams)) {
        entry.controller.abort();
      }
      set({ activeStreams: {} });
    },

    reset: () => {
      const streams = get().activeStreams;
      for (const entry of Object.values(streams)) {
        entry.controller.abort();
      }
      set({
        sessions: [],
        searchQuery: '',
        activeSessionId: null,
        messagesBySession: {},
        artifactStatesByMessage: {},
        activeStreams: {},
        isLoadingSessions: false,
        isLoadingMessages: false,
        isSending: false,
        error: null,
      });
    },
  };
});
