import React, { useEffect, useRef, useState } from 'react';
import {
  Bot,
  RefreshCw,
  Send,
  Sparkles,
  Trash2,
  User,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { clsx } from 'clsx';
import useWebSocket, { WS_STATUS } from '../hooks/useWebSocket';
import { formatDateTime } from '../utils/formatters';

const SUGGESTED_PROMPTS = [
  'Analyze RELIANCE',
  'Forecast TCS for 12 weeks',
  'Should I buy INFY?',
  'Market sentiment today',
];

const INITIAL_WELCOME = {
  id: 'welcome',
  role: 'assistant',
  content:
    '### Welcome to NiftyAI Agent\nI can analyze Nifty 50 stocks, inspect technical indicators (RSI, MACD, Moving Averages), run multi-week AI price forecasts, and evaluate market sentiment.\n\nTry clicking one of the suggested prompts below or ask about any NSE symbol.',
  timestamp: new Date().toISOString(),
  isStreaming: false,
};

/**
 * Render inline markdown-like spans (**bold**, *italic*, `code`) safely as React elements.
 */
function renderInlineFormatting(text, keyPrefix = 'inline') {
  const tokens = String(text).split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g);
  return tokens.map((token, idx) => {
    const key = `${keyPrefix}-${idx}`;
    if (token.startsWith('**') && token.endsWith('**') && token.length > 4) {
      return (
        <strong key={key} className="font-semibold text-white">
          {token.slice(2, -2)}
        </strong>
      );
    }
    if (token.startsWith('`') && token.endsWith('`') && token.length > 2) {
      return (
        <code
          key={key}
          className="px-1.5 py-0.5 rounded bg-gray-950 border border-gray-700 text-purple-300 font-mono text-xs"
        >
          {token.slice(1, -1)}
        </code>
      );
    }
    if (token.startsWith('*') && token.endsWith('*') && token.length > 2) {
      return (
        <em key={key} className="italic text-gray-200">
          {token.slice(1, -1)}
        </em>
      );
    }
    return <React.Fragment key={key}>{token}</React.Fragment>;
  });
}

/**
 * Lightweight, XSS-safe markdown-like renderer for agent messages.
 */
function FormattedMessage({ content }) {
  if (!content) return null;

  const blocks = String(content).split(/(```[\s\S]*?```)/g);

  return (
    <div className="space-y-2 text-sm leading-relaxed text-gray-200">
      {blocks.map((block, bIdx) => {
        if (block.startsWith('```') && block.endsWith('```')) {
          const inner = block.slice(3, -3).replace(/^[a-zA-Z0-9_-]+\n/, '');
          return (
            <pre
              key={`code-${bIdx}`}
              className="p-3 rounded-lg bg-gray-950 border border-gray-800 overflow-x-auto text-xs font-mono text-gray-200"
            >
              <code>{inner}</code>
            </pre>
          );
        }

        const lines = block.split('\n');
        return (
          <div key={`block-${bIdx}`} className="space-y-1.5">
            {lines.map((line, lIdx) => {
              const trimmed = line.trim();
              if (!trimmed) {
                return <div key={`sp-${lIdx}`} className="h-1" />;
              }
              if (trimmed.startsWith('### ')) {
                return (
                  <h4
                    key={`h3-${lIdx}`}
                    className="text-sm font-bold text-purple-300 pt-1"
                  >
                    {renderInlineFormatting(trimmed.slice(4), `h3-${bIdx}-${lIdx}`)}
                  </h4>
                );
              }
              if (trimmed.startsWith('## ')) {
                return (
                  <h3
                    key={`h2-${lIdx}`}
                    className="text-base font-bold text-white pt-1"
                  >
                    {renderInlineFormatting(trimmed.slice(3), `h2-${bIdx}-${lIdx}`)}
                  </h3>
                );
              }
              if (trimmed.startsWith('# ')) {
                return (
                  <h2
                    key={`h1-${lIdx}`}
                    className="text-lg font-bold text-white pt-1"
                  >
                    {renderInlineFormatting(trimmed.slice(2), `h1-${bIdx}-${lIdx}`)}
                  </h2>
                );
              }
              if (trimmed.startsWith('> ')) {
                return (
                  <blockquote
                    key={`bq-${lIdx}`}
                    className="pl-3 border-l-2 border-purple-500/60 text-gray-300 italic"
                  >
                    {renderInlineFormatting(trimmed.slice(2), `bq-${bIdx}-${lIdx}`)}
                  </blockquote>
                );
              }
              if (/^[-*•]\s+/.test(trimmed)) {
                return (
                  <div key={`ul-${lIdx}`} className="flex items-start gap-2 pl-1">
                    <span className="text-purple-400 mt-0.5">•</span>
                    <span className="flex-1">
                      {renderInlineFormatting(
                        trimmed.replace(/^[-*•]\s+/, ''),
                        `ul-${bIdx}-${lIdx}`
                      )}
                    </span>
                  </div>
                );
              }
              if (/^\d+\.\s+/.test(trimmed)) {
                const match = trimmed.match(/^(\d+\.)\s+(.*)$/);
                return (
                  <div key={`ol-${lIdx}`} className="flex items-start gap-2 pl-1">
                    <span className="text-blue-400 font-mono text-xs mt-0.5">
                      {match?.[1]}
                    </span>
                    <span className="flex-1">
                      {renderInlineFormatting(
                        match?.[2] || trimmed,
                        `ol-${bIdx}-${lIdx}`
                      )}
                    </span>
                  </div>
                );
              }

              return (
                <p key={`p-${lIdx}`}>
                  {renderInlineFormatting(line, `p-${bIdx}-${lIdx}`)}
                </p>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

export default function AgentChat() {
  const [messages, setMessages] = useState([INITIAL_WELCOME]);
  const [input, setInput] = useState('');
  const [isThinking, setIsThinking] = useState(false);
  const [thinkingLabel, setThinkingLabel] = useState('NiftyAI is analyzing...');
  const messagesEndRef = useRef(null);
  const streamingMsgIdRef = useRef(null);

  const handleIncomingMessage = (payload) => {
    if (typeof payload === 'string') {
      streamingMsgIdRef.current = null;
      setIsThinking(false);
      setMessages((prev) => [
        ...prev,
        {
          id: `agent-${Date.now()}-${Math.random()}`,
          role: 'assistant',
          content: payload,
          timestamp: new Date().toISOString(),
          isStreaming: false,
        },
      ]);
      return;
    }

    if (!payload || typeof payload !== 'object') return;

    const msgType = String(payload.type || '').toLowerCase();
    const textChunk =
      payload.content ??
      payload.token ??
      payload.delta ??
      payload.chunk ??
      payload.message ??
      payload.response ??
      payload.answer ??
      payload.text ??
      '';

    if (msgType === 'thinking' || msgType === 'status' || msgType === 'tool_call') {
      setIsThinking(true);
      setThinkingLabel(
        textChunk || payload.status || 'Analyzing market data...'
      );
      return;
    }

    if (msgType === 'chunk' || msgType === 'token' || msgType === 'stream' || msgType === 'delta') {
      setIsThinking(false);
      setMessages((prev) => {
        if (!streamingMsgIdRef.current) {
          const newId = `stream-${Date.now()}`;
          streamingMsgIdRef.current = newId;
          return [
            ...prev,
            {
              id: newId,
              role: 'assistant',
              content: String(textChunk),
              timestamp: new Date().toISOString(),
              isStreaming: true,
            },
          ];
        }
        return prev.map((m) =>
          m.id === streamingMsgIdRef.current
            ? { ...m, content: m.content + String(textChunk) }
            : m
        );
      });
      return;
    }

    if (msgType === 'done' || msgType === 'end' || msgType === 'complete') {
      const currentStreamId = streamingMsgIdRef.current;
      streamingMsgIdRef.current = null;
      setIsThinking(false);
      setThinkingLabel('NiftyAI is analyzing...');

      if (currentStreamId) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === currentStreamId
              ? {
                  ...m,
                  content: m.content || String(textChunk || ''),
                  isStreaming: false,
                }
              : m
          )
        );
      } else if (textChunk) {
        setMessages((prev) => [
          ...prev,
          {
            id: `agent-${Date.now()}`,
            role: 'assistant',
            content: String(textChunk),
            timestamp: new Date().toISOString(),
            isStreaming: false,
          },
        ]);
      }
      return;
    }

    if (msgType === 'error') {
      streamingMsgIdRef.current = null;
      setIsThinking(false);
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: 'assistant',
          isError: true,
          content:
            String(textChunk || payload.error || 'The agent encountered an error while processing your request.'),
          timestamp: new Date().toISOString(),
          isStreaming: false,
        },
      ]);
      return;
    }

    // Standard full response
    const finalText = textChunk || JSON.stringify(payload, null, 2);
    const currentStreamId = streamingMsgIdRef.current;
    streamingMsgIdRef.current = null;
    setIsThinking(false);

    if (currentStreamId) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === currentStreamId
            ? { ...m, content: String(finalText), isStreaming: false }
            : m
        )
      );
    } else {
      setMessages((prev) => [
        ...prev,
        {
          id: `agent-${Date.now()}-${Math.random()}`,
          role: 'assistant',
          content: String(finalText),
          timestamp: new Date().toISOString(),
          isStreaming: false,
        },
      ]);
    }
  };

  const { status, isConnected, sendMessage, reconnect } = useWebSocket(
    '/ws/agent',
    {
      onMessage: handleIncomingMessage,
      onError: () => {
        setIsThinking(false);
      },
    }
  );

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isThinking]);

  const submitPrompt = (rawText) => {
    const text = rawText.trim();
    if (!text) return;

    const userMsg = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: text,
      timestamp: new Date().toISOString(),
    };

    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    streamingMsgIdRef.current = null;

    const sent = sendMessage({
      message: text,
      query: text,
      prompt: text,
    });

    if (sent) {
      setIsThinking(true);
      setThinkingLabel('NiftyAI is analyzing...');
    } else {
      setIsThinking(false);
      setMessages((prev) => [
        ...prev,
        {
          id: `ws-offline-${Date.now()}`,
          role: 'assistant',
          isError: true,
          content:
            'WebSocket is not connected to `/ws/agent`. Click **Reconnect** in the header once the FastAPI backend is running at `http://localhost:8000`.',
          timestamp: new Date().toISOString(),
        },
      ]);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    submitPrompt(input);
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      submitPrompt(input);
    }
  };

  const handleClear = () => {
    streamingMsgIdRef.current = null;
    setIsThinking(false);
    setMessages([INITIAL_WELCOME]);
  };

  const statusMeta = {
    [WS_STATUS.CONNECTED]: {
      label: 'Connected',
      classes: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
      Icon: Wifi,
    },
    [WS_STATUS.CONNECTING]: {
      label: 'Connecting...',
      classes: 'bg-blue-500/15 text-blue-400 border-blue-500/30',
      Icon: Wifi,
    },
    [WS_STATUS.RECONNECTING]: {
      label: 'Reconnecting...',
      classes: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
      Icon: RefreshCw,
    },
    [WS_STATUS.DISCONNECTED]: {
      label: 'Disconnected',
      classes: 'bg-gray-800 text-gray-400 border-gray-700',
      Icon: WifiOff,
    },
    [WS_STATUS.ERROR]: {
      label: 'Connection Error',
      classes: 'bg-red-500/15 text-red-400 border-red-500/30',
      Icon: WifiOff,
    },
  }[status] || {
    label: 'Disconnected',
    classes: 'bg-gray-800 text-gray-400 border-gray-700',
    Icon: WifiOff,
  };

  const StatusIcon = statusMeta.Icon;

  return (
    <div className="flex flex-col h-[calc(100vh-8.5rem)] min-h-[520px] rounded-2xl bg-gray-900 border border-gray-800 overflow-hidden shadow-terminal">
      {/* Chat Header */}
      <div className="px-5 py-3.5 bg-gray-900 border-b border-gray-800 flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-purple-500/15 border border-purple-500/30 flex items-center justify-center">
            <Bot className="w-5 h-5 text-purple-400" />
          </div>
          <div>
            <h2 className="text-sm sm:text-base font-semibold text-gray-100 flex items-center gap-2">
              NiftyAI Trading Agent
              <Sparkles className="w-3.5 h-3.5 text-purple-400" />
            </h2>
            <p className="text-xs text-gray-400">
              Real-time WebSocket intelligence for Indian equities
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          <span
            className={clsx(
              'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border',
              statusMeta.classes
            )}
          >
            <StatusIcon
              className={clsx(
                'w-3.5 h-3.5',
                status === WS_STATUS.RECONNECTING && 'animate-spin'
              )}
            />
            {statusMeta.label}
          </span>

          {!isConnected && (
            <button
              type="button"
              onClick={reconnect}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-200 text-xs font-medium border border-gray-700 transition-colors"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Reconnect
            </button>
          )}

          <button
            type="button"
            onClick={handleClear}
            className="p-2 rounded-lg text-gray-400 hover:text-gray-200 hover:bg-gray-800 transition-colors"
            title="Clear chat history"
            aria-label="Clear chat history"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Messages Area */}
      <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4 bg-gray-950/50">
        {messages.map((msg) => {
          const isUser = msg.role === 'user';
          return (
            <div
              key={msg.id}
              className={clsx(
                'flex items-start gap-3',
                isUser ? 'justify-end' : 'justify-start'
              )}
            >
              {!isUser && (
                <div className="w-8 h-8 rounded-lg bg-purple-500/15 border border-purple-500/30 flex items-center justify-center shrink-0 mt-0.5">
                  <Bot className="w-4 h-4 text-purple-400" />
                </div>
              )}

              <div
                className={clsx(
                  'max-w-[85%] sm:max-w-[75%] rounded-2xl px-4 py-3 shadow-sm',
                  isUser
                    ? 'bg-blue-600 text-white rounded-br-sm'
                    : msg.isError
                    ? 'bg-red-500/10 border border-red-500/30 text-red-200 rounded-bl-sm'
                    : 'bg-gray-800/90 border border-gray-700/80 text-gray-100 rounded-bl-sm'
                )}
              >
                {isUser ? (
                  <p className="text-sm whitespace-pre-wrap leading-relaxed">
                    {msg.content}
                  </p>
                ) : (
                  <FormattedMessage content={msg.content} />
                )}

                <div
                  className={clsx(
                    'text-[10px] mt-1.5 flex items-center gap-2',
                    isUser ? 'text-blue-200/80 justify-end' : 'text-gray-500'
                  )}
                >
                  <span>{formatDateTime(msg.timestamp)}</span>
                  {msg.isStreaming && (
                    <span className="text-purple-400 animate-pulse">streaming...</span>
                  )}
                </div>
              </div>

              {isUser && (
                <div className="w-8 h-8 rounded-lg bg-blue-600/20 border border-blue-500/30 flex items-center justify-center shrink-0 mt-0.5">
                  <User className="w-4 h-4 text-blue-400" />
                </div>
              )}
            </div>
          );
        })}

        {/* Thinking Indicator */}
        {isThinking && (
          <div className="flex items-start gap-3">
            <div className="w-8 h-8 rounded-lg bg-purple-500/15 border border-purple-500/30 flex items-center justify-center shrink-0">
              <Bot className="w-4 h-4 text-purple-400 animate-pulse" />
            </div>
            <div className="rounded-2xl rounded-bl-sm bg-gray-800/90 border border-gray-700/80 px-4 py-3 flex items-center gap-3">
              <div className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-full bg-purple-400 animate-bounce [animation-delay:-0.3s]" />
                <span className="w-2 h-2 rounded-full bg-purple-400 animate-bounce [animation-delay:-0.15s]" />
                <span className="w-2 h-2 rounded-full bg-purple-400 animate-bounce" />
              </div>
              <span className="text-xs text-gray-300">{thinkingLabel}</span>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Suggested Prompts + Input Bar */}
      <div className="p-4 bg-gray-900 border-t border-gray-800 space-y-3 shrink-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-medium text-gray-500 mr-1">
            Try asking:
          </span>
          {SUGGESTED_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              onClick={() => submitPrompt(prompt)}
              className="px-3 py-1 rounded-full bg-gray-950 hover:bg-gray-800 border border-gray-800 hover:border-purple-500/40 text-xs text-gray-300 hover:text-purple-300 transition-colors"
            >
              {prompt}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="flex items-end gap-2.5">
          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask NiftyAI about any Nifty 50 stock, forecast, or market sentiment..."
            className="flex-1 resize-none rounded-xl bg-gray-950 border border-gray-800 px-4 py-2.5 text-sm text-gray-100 placeholder-gray-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/40 max-h-32"
          />
          <button
            type="submit"
            disabled={!input.trim()}
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-40 disabled:pointer-events-none text-white text-sm font-medium transition-colors shrink-0"
          >
            <Send className="w-4 h-4" />
            <span className="hidden sm:inline">Send</span>
          </button>
        </form>
      </div>
    </div>
  );
}
