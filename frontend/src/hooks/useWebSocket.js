import { useCallback, useEffect, useRef, useState } from 'react';
import { getAgentWebSocketUrl } from '../api/client';

export const WS_STATUS = {
  CONNECTING: 'connecting',
  CONNECTED: 'connected',
  RECONNECTING: 'reconnecting',
  DISCONNECTED: 'disconnected',
  ERROR: 'error',
};

/**
 * Custom React hook for managing WebSocket lifecycle, messaging, and exponential backoff reconnection.
 */
export function useWebSocket(path = '/ws/agent', options = {}) {
  const {
    autoConnect = true,
    reconnect = true,
    reconnectInterval = 2000,
    maxReconnectInterval = 15000,
    maxReconnectAttempts = 6,
    onOpen,
    onMessage,
    onClose,
    onError,
  } = options;

  const [status, setStatus] = useState(
    autoConnect ? WS_STATUS.CONNECTING : WS_STATUS.DISCONNECTED
  );
  const [lastMessage, setLastMessage] = useState(null);
  const [error, setError] = useState(null);
  const [reconnectAttempt, setReconnectAttempt] = useState(0);

  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const shouldReconnectRef = useRef(reconnect);
  const attemptsRef = useRef(0);
  const mountedRef = useRef(true);

  const callbacksRef = useRef({ onOpen, onMessage, onClose, onError });
  callbacksRef.current = { onOpen, onMessage, onClose, onError };

  const clearReconnectTimer = useCallback(() => {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }, []);

  const disconnect = useCallback(() => {
    shouldReconnectRef.current = false;
    clearReconnectTimer();
    const ws = wsRef.current;
    wsRef.current = null;
    if (ws) {
      if (
        ws.readyState === WebSocket.OPEN ||
        ws.readyState === WebSocket.CONNECTING
      ) {
        ws.close(1000, 'Client disconnected');
      }
    }
    if (mountedRef.current) {
      setStatus(WS_STATUS.DISCONNECTED);
    }
  }, [clearReconnectTimer]);

  const connect = useCallback(() => {
    if (!mountedRef.current) return;

    clearReconnectTimer();
    shouldReconnectRef.current = reconnect;

    if (
      wsRef.current &&
      (wsRef.current.readyState === WebSocket.OPEN ||
        wsRef.current.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }

    const url = path.startsWith('ws://') || path.startsWith('wss://')
      ? path
      : getAgentWebSocketUrl(path);

    setError(null);
    setStatus(
      attemptsRef.current > 0 ? WS_STATUS.RECONNECTING : WS_STATUS.CONNECTING
    );

    let ws;
    try {
      ws = new WebSocket(url);
    } catch (err) {
      setStatus(WS_STATUS.ERROR);
      setError(err?.message || 'Failed to establish WebSocket connection');
      return;
    }

    wsRef.current = ws;

    ws.onopen = (event) => {
      if (!mountedRef.current || wsRef.current !== ws) return;
      attemptsRef.current = 0;
      setReconnectAttempt(0);
      setError(null);
      setStatus(WS_STATUS.CONNECTED);
      callbacksRef.current.onOpen?.(event);
    };

    ws.onmessage = (event) => {
      if (!mountedRef.current || wsRef.current !== ws) return;
      let parsed = event.data;
      if (typeof event.data === 'string') {
        try {
          parsed = JSON.parse(event.data);
        } catch {
          parsed = event.data;
        }
      }
      setLastMessage(parsed);
      callbacksRef.current.onMessage?.(parsed, event);
    };

    ws.onerror = (event) => {
      if (!mountedRef.current || wsRef.current !== ws) return;
      setError('WebSocket connection error');
      setStatus(WS_STATUS.ERROR);
      callbacksRef.current.onError?.(event);
    };

    ws.onclose = (event) => {
      if (!mountedRef.current || wsRef.current !== ws) return;
      wsRef.current = null;
      callbacksRef.current.onClose?.(event);

      if (
        shouldReconnectRef.current &&
        event.code !== 1000 &&
        attemptsRef.current < maxReconnectAttempts
      ) {
        attemptsRef.current += 1;
        setReconnectAttempt(attemptsRef.current);
        setStatus(WS_STATUS.RECONNECTING);

        const delay = Math.min(
          reconnectInterval * Math.pow(1.5, attemptsRef.current - 1),
          maxReconnectInterval
        );

        reconnectTimerRef.current = setTimeout(() => {
          if (mountedRef.current && shouldReconnectRef.current) {
            connect();
          }
        }, delay);
      } else {
        setStatus(WS_STATUS.DISCONNECTED);
      }
    };
  }, [
    clearReconnectTimer,
    maxReconnectAttempts,
    maxReconnectInterval,
    path,
    reconnect,
    reconnectInterval,
  ]);

  const sendMessage = useCallback((payload) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return false;
    }
    const serialized =
      typeof payload === 'string' ? payload : JSON.stringify(payload);
    ws.send(serialized);
    return true;
  }, []);

  const manualReconnect = useCallback(() => {
    attemptsRef.current = 0;
    setReconnectAttempt(0);
    disconnect();
    shouldReconnectRef.current = reconnect;
    setTimeout(() => {
      if (mountedRef.current) {
        connect();
      }
    }, 50);
  }, [connect, disconnect, reconnect]);

  useEffect(() => {
    mountedRef.current = true;
    shouldReconnectRef.current = reconnect;

    if (autoConnect) {
      connect();
    }

    return () => {
      mountedRef.current = false;
      shouldReconnectRef.current = false;
      clearReconnectTimer();
      const ws = wsRef.current;
      wsRef.current = null;
      if (
        ws &&
        (ws.readyState === WebSocket.OPEN ||
          ws.readyState === WebSocket.CONNECTING)
      ) {
        ws.close(1000, 'Component unmounted');
      }
    };
  }, [autoConnect, clearReconnectTimer, connect, reconnect]);

  return {
    status,
    isConnected: status === WS_STATUS.CONNECTED,
    lastMessage,
    error,
    reconnectAttempt,
    sendMessage,
    connect,
    disconnect,
    reconnect: manualReconnect,
  };
}

export default useWebSocket;
