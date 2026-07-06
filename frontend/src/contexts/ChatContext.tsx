import {
  createContext,
  useContext,
  useState,
  useCallback,
  useRef,
  type ReactNode,
} from 'react';
import {
  sendMessage as apiSendMessage,
  healthCheck as apiHealthCheck,
  ChatClientError,
} from '../api/chatClient';
import type {
  ChatMessage,
  ConversationState,
  Collection,
} from '../types/api';

interface ChatContextValue {
  messages: ChatMessage[];
  sessionId: string | null;
  conversationState: ConversationState;
  isLoading: boolean;
  isConnected: boolean;
  collections: Collection[];
  queryables: string[];
  features: GeoJSON.Feature[];
  requestUsed: string | null;
  sendMessage: (text: string) => Promise<void>;
  clearChat: () => void;
  checkHealth: () => Promise<boolean>;
}

const STORAGE_KEY = 'ogcapi-chat';

function loadMessages(): ChatMessage[] {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored) {
      return JSON.parse(stored);
    }
  } catch {
    // ignore
  }
  return [];
}

function persistMessages(messages: ChatMessage[]) {
  try {
    // Only keep last 100 messages
    const toStore = messages.slice(-100);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(toStore));
  } catch {
    // ignore
  }
}

const ChatContext = createContext<ChatContextValue | null>(null);

export function ChatProvider({ children }: { children: ReactNode }) {
  const [messages, setMessages] = useState<ChatMessage[]>(loadMessages);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [conversationState, setConversationState] =
    useState<ConversationState>('idle');
  const [isLoading, setIsLoading] = useState(false);
  const [isConnected, setIsConnected] = useState(false);
  const [collections, setCollections] = useState<Collection[]>([]);
  const [queryables, setQueryables] = useState<string[]>([]);
  const [features, setFeatures] = useState<GeoJSON.Feature[]>([]);
  const [requestUsed, setRequestUsed] = useState<string | null>(null);

  const featuresRef = useRef(features);
  featuresRef.current = features;

  const sendMessage = useCallback(async (text: string) => {
    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: text,
      timestamp: Date.now(),
    };

    setMessages((prev) => {
      const next = [...prev, userMsg];
      persistMessages(next);
      return next;
    });
    setIsLoading(true);

    try {
      const response = await apiSendMessage(text, sessionId ?? undefined);

      // Update session
      setSessionId(response.session_id);
      setConversationState(response.state as ConversationState);

      // Update collections/queryables if present
      if (response.collections) {
        setCollections(response.collections);
      }
      if (response.queryables) {
        setQueryables(response.queryables);
      }

      // Update features
      if (response.features && response.features.length > 0) {
        setFeatures((prev) => [...prev, ...response.features!]);
      }

      // Update request used
      if (response.request_used) {
        setRequestUsed(response.request_used);
      }

      const agentMsg: ChatMessage = {
        id: `agent-${Date.now()}`,
        role: 'agent',
        content: response.response,
        timestamp: Date.now(),
        features: response.features,
        requestUsed: response.request_used,
      };

      setMessages((prev) => {
        const next = [...prev, agentMsg];
        persistMessages(next);
        return next;
      });

      setIsConnected(true);
    } catch (err) {
      let errorMsg = 'Failed to connect to the API.';

      if (err instanceof ChatClientError) {
        if (err.status === 503) {
          errorMsg =
            'Ollama is not running. Please start it with `ollama serve` and ensure the model is pulled.';
        } else {
          errorMsg = `API error: ${err.message}`;
        }
      } else if (err instanceof Error) {
        errorMsg = `Network error: ${err.message}`;
      }

      const errMsg: ChatMessage = {
        id: `error-${Date.now()}`,
        role: 'agent',
        content: `**Error:** ${errorMsg}`,
        timestamp: Date.now(),
      };

      setMessages((prev) => {
        const next = [...prev, errMsg];
        persistMessages(next);
        return next;
      });
    } finally {
      setIsLoading(false);
    }
  }, [sessionId]);

  const clearChat = useCallback(() => {
    setMessages([]);
    setSessionId(null);
    setConversationState('idle');
    setCollections([]);
    setQueryables([]);
    setFeatures([]);
    setRequestUsed(null);
    localStorage.removeItem(STORAGE_KEY);
  }, []);

  const checkHealth = useCallback(async () => {
    try {
      await apiHealthCheck();
      setIsConnected(true);
      return true;
    } catch {
      setIsConnected(false);
      return false;
    }
  }, []);

  return (
    <ChatContext.Provider
      value={{
        messages,
        sessionId,
        conversationState,
        isLoading,
        isConnected,
        collections,
        queryables,
        features: featuresRef.current,
        requestUsed,
        sendMessage,
        clearChat,
        checkHealth,
      }}
    >
      {children}
    </ChatContext.Provider>
  );
}

export function useChat(): ChatContextValue {
  const ctx = useContext(ChatContext);
  if (!ctx) {
    throw new Error('useChat must be used within a ChatProvider');
  }
  return ctx;
}
