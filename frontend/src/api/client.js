import axios from 'axios';

export const apiClient = axios.create({
  baseURL: '/api',
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const detail =
      error.response?.data?.detail ||
      error.response?.data?.message ||
      error.response?.data?.error ||
      error.message ||
      'An unexpected network error occurred';

    const enhancedError = new Error(
      typeof detail === 'string' ? detail : JSON.stringify(detail)
    );
    enhancedError.status = error.response?.status;
    enhancedError.data = error.response?.data;
    enhancedError.originalError = error;
    return Promise.reject(enhancedError);
  }
);

/**
 * Fetch list of all Nifty stocks (supports search, filter, pagination params).
 */
export async function getStocks(params = {}) {
  const { data } = await apiClient.get('/stocks', { params });
  return data;
}

/**
 * Fetch detailed profile and price history for a single stock symbol.
 */
export async function getStock(symbol, params = {}) {
  const { data } = await apiClient.get(`/stocks/${encodeURIComponent(symbol)}`, {
    params,
  });
  return data;
}

/**
 * Fetch historical OHLCV prices for a stock symbol.
 */
export async function getStockPrices(symbol, params = {}) {
  const { data } = await apiClient.get(
    `/stocks/${encodeURIComponent(symbol)}/prices`,
    { params }
  );
  return data;
}

/**
 * Fetch forecast series and model metadata for a stock symbol.
 */
export async function getStockForecast(symbol, params = {}) {
  const queryParams = { ...params };
  if (queryParams.weeks && !queryParams.horizon_days) {
    queryParams.horizon_days = Math.min(365, Math.max(7, Number(queryParams.weeks) * 7));
    delete queryParams.weeks;
    delete queryParams.horizon;
  }
  const { data } = await apiClient.get(
    `/stocks/${encodeURIComponent(symbol)}/forecast`,
    { params: queryParams }
  );
  return data;
}

/**
 * Trigger a fresh forecast generation for a stock symbol.
 */
export async function refreshStockForecast(symbol, params = {}) {
  return getStockForecast(symbol, params);
}

/**
 * Fetch technical indicators and signal summary for a stock symbol.
 */
export async function getStockAnalysis(symbol, params = {}) {
  const { data } = await apiClient.get(
    `/stocks/${encodeURIComponent(symbol)}/analysis`,
    { params }
  );
  return data;
}

/**
 * Fetch sentiment score and news sentiment items for a stock symbol.
 */
export async function getStockSentiment(symbol, params = {}) {
  const { data } = await apiClient.get(
    `/stocks/${encodeURIComponent(symbol)}/sentiment`,
    { params }
  );
  return data;
}

/**
 * Fetch AI trading recommendation and reasoning for a stock symbol.
 */
export async function getStockRecommendation(symbol, params = {}) {
  const { data } = await apiClient.get(
    `/stocks/${encodeURIComponent(symbol)}/recommendation`,
    { params }
  );
  return data;
}

/**
 * Fetch all stock recommendations across the universe.
 */
export async function getRecommendations(params = {}) {
  const { data } = await apiClient.get('/recommendations', {
    params,
    timeout: 120000,
  });
  return data;
}

/**
 * Fetch main dashboard summary (Nifty 50 index, top gainers/losers, market sentiment, top picks).
 */
export async function getDashboardSummary() {
  const { data } = await apiClient.get('/dashboard/summary');
  return data;
}

/**
 * Trigger backend batch ingestion pipeline for Nifty 50 stocks.
 */
export async function triggerBatchIngestion(payload = {}) {
  try {
    const { data } = await apiClient.post('/batch/ingest', payload, {
      timeout: 120000,
    });
    return data;
  } catch (err) {
    if (err.status === 404) {
      const { data } = await apiClient.post('/ingestion/batch', payload, {
        timeout: 120000,
      });
      return data;
    }
    throw err;
  }
}

/**
 * Build WebSocket URL for the AI trading agent (/ws/agent).
 */
export function getAgentWebSocketUrl(path = '/ws/agent') {
  const envWsBase = import.meta.env?.VITE_WS_URL;
  if (envWsBase) {
    const normalizedBase = envWsBase.replace(/\/$/, '');
    const normalizedPath = path.startsWith('/') ? path : `/${path}`;
    return `${normalizedBase}${normalizedPath}`;
  }

  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const host = window.location.host;
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${protocol}//${host}${normalizedPath}`;
}

/**
 * Create a managed WebSocket connection to /ws/agent.
 */
export function connectAgentWebSocket({
  path = '/ws/agent',
  onOpen,
  onMessage,
  onError,
  onClose,
} = {}) {
  const url = getAgentWebSocketUrl(path);
  const ws = new WebSocket(url);

  if (onOpen) ws.addEventListener('open', onOpen);
  if (onMessage) ws.addEventListener('message', onMessage);
  if (onError) ws.addEventListener('error', onError);
  if (onClose) ws.addEventListener('close', onClose);

  return ws;
}

export default apiClient;
