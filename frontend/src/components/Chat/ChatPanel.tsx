import { useEffect, useRef } from 'react';
import { FiMessageSquare, FiX, FiTrash2 } from 'react-icons/fi';
import { useChat } from '../../contexts/ChatContext';
import { MessageBubble } from './MessageBubble';
import { ChatInput } from './ChatInput';
import { SuggestedActions } from './SuggestedActions';
import { StateIndicator } from './StateIndicator';

interface ChatPanelProps {
  isOpen: boolean;
  onToggle: () => void;
}

export function ChatPanel({ isOpen, onToggle }: ChatPanelProps) {
  const {
    messages,
    isLoading,
    conversationState,
    collections,
    sendMessage,
    clearChat,
  } = useChat();
  const scrollRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      requestAnimationFrame(() => {
        el.scrollTop = el.scrollHeight;
      });
    }
  }, [messages, isLoading]);

  return (
    <>
      {/* Toggle button - always visible */}
      <button
        onClick={onToggle}
        className="fixed top-4 right-4 z-50 w-11 h-11 bg-blue-600 text-white rounded-full shadow-lg flex items-center justify-center hover:bg-blue-700 transition-colors"
        title={isOpen ? 'Close chat' : 'Open chat'}
      >
        {isOpen ? <FiX size={20} /> : <FiMessageSquare size={20} />}
      </button>

      {/* Chat panel */}
      <div
        className={`fixed top-0 right-0 z-40 h-full bg-white shadow-2xl border-l border-gray-200 transition-transform duration-300 ease-in-out ${
          isOpen ? 'translate-x-0' : 'translate-x-full'
        }`}
        style={{ width: 'min(400px, 100vw)' }}
      >
        <div className="flex flex-col h-full">
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 bg-white">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-full bg-blue-500 flex items-center justify-center">
                <span className="text-white text-xs font-bold">OGC</span>
              </div>
              <div>
                <h2 className="text-sm font-semibold text-gray-800">OGC Features Agent</h2>
                <p className="text-[10px] text-gray-400">Natural language geospatial queries</p>
              </div>
            </div>
            <button
              onClick={clearChat}
              className="p-1.5 rounded-lg hover:bg-gray-100 text-gray-400 hover:text-gray-600 transition-colors"
              title="Clear chat"
            >
              <FiTrash2 size={16} />
            </button>
          </div>

          {/* State indicator */}
          <StateIndicator state={conversationState} />

          {/* Messages */}
          <div ref={scrollRef} className="flex-1 overflow-y-auto chat-scroll px-3 py-3">
            {messages.length === 0 ? (
              <div className="flex flex-col items-center justify-center h-full text-center px-4">
                <div className="w-16 h-16 rounded-full bg-blue-50 flex items-center justify-center mb-4">
                  <FiMessageSquare size={28} className="text-blue-500" />
                </div>
                <h3 className="text-lg font-semibold text-gray-700 mb-2">
                  OGC Features Specialist
                </h3>
                <p className="text-sm text-gray-500 mb-4">
                  Ask me about any geospatial data! I can search castles, windmills, lakes, and
                  more from OGC API Features services worldwide.
                </p>
                <p className="text-xs text-gray-400">
                  Try: "Show me castles in Gelderland"
                </p>
              </div>
            ) : (
              <>
                {messages.map((msg) => (
                  <MessageBubble key={msg.id} message={msg} />
                ))}
                {isLoading && (
                  <div className="flex justify-start mb-3">
                    <div className="w-7 h-7 rounded-full bg-blue-500 flex items-center justify-center mr-2 flex-shrink-0">
                      <span className="text-white text-xs font-bold">AI</span>
                    </div>
                    <div className="bg-gray-100 rounded-2xl rounded-bl-md px-4 py-3">
                      <div className="flex gap-1">
                        <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce [animation-delay:-0.3s]" />
                        <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce [animation-delay:-0.15s]" />
                        <span className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" />
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>

          {/* Suggested actions */}
          <SuggestedActions collections={collections} onSelect={sendMessage} />

          {/* Input */}
          <ChatInput
            onSend={sendMessage}
            disabled={isLoading}
            placeholder={
              conversationState === 'need_base_url'
                ? 'Enter the OGC server URL...'
                : conversationState === 'need_collection'
                ? 'Type a collection name...'
                : conversationState === 'need_properties'
                ? 'Describe your filters...'
                : undefined
            }
          />
        </div>
      </div>
    </>
  );
}
