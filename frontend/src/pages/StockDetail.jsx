import React, { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  BarChart3,
  Brain,
  ExternalLink,
  LineChart,
  MessageSquare,
  Newspaper,
  RefreshCw,
  ShieldAlert,
  Target,
} from 'lucide-react';
import { clsx } from 'clsx';
import {
  getStock,
  getStockAnalysis,
  getStockForecast,
  getStockRecommendation,
  getStockSentiment,
  getStocks,
  refreshStockForecast,
} from '../api/client';
import LoadingSpinner from '../components/LoadingSpinner';
import ErrorMessage from '../components/ErrorMessage';
import RecommendationBadge from '../components/RecommendationBadge';
import PriceChart from '../components/charts/PriceChart';
import ForecastChart from '../components/charts/ForecastChart';
import SentimentGauge from '../components/charts/SentimentGauge';
import TechnicalIndicators from '../components/charts/TechnicalIndicators';
import {
  formatCompactCurrency,
  formatCurrency,
  formatDate,
  formatNumber,
  formatPercent,
  formatVolume,
  getChangeColor,
  toFiniteNumber,
} from '../utils/formatters';

const TABS = [
  { id: 'overview', label: 'Overview', icon: BarChart3 },
  { id: 'technical', label: 'Technical', icon: Activity },
  { id: 'forecast', label: 'Forecast', icon: LineChart },
  { id: 'sentiment', label: 'Sentiment', icon: MessageSquare },
];

export default function StockDetail() {
  const { symbol = '' } = useParams();
  const decodedSymbol = decodeURIComponent(symbol).toUpperCase();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState('overview');

  const stockQuery = useQuery({
    queryKey: ['stock', decodedSymbol],
    queryFn: () => getStock(decodedSymbol, { period: '1y' }),
    enabled: Boolean(decodedSymbol),
  });

  const allStocksQuery = useQuery({
    queryKey: ['stocks'],
    queryFn: () => getStocks(),
  });

  const matchedQuote = useMemo(() => {
    const list = Array.isArray(allStocksQuery.data)
      ? allStocksQuery.data
      : allStocksQuery.data?.stocks || [];
    const base = decodedSymbol.replace(/\.NS$/i, '');
    return list.find(
      (s) =>
        s.symbol?.toUpperCase() === decodedSymbol ||
        s.symbol?.toUpperCase() === `${base}.NS`
    );
  }, [allStocksQuery.data, decodedSymbol]);

  const priceHistory = useMemo(() => {
    const s = stockQuery.data;
    if (!s) return [];
    const arr = s.prices || s.history || s.historical_prices || s.ohlcv;
    return Array.isArray(arr) ? arr : [];
  }, [stockQuery.data]);

  const analysisQuery = useQuery({
    queryKey: ['stockAnalysis', decodedSymbol],
    queryFn: () => getStockAnalysis(decodedSymbol),
    enabled: Boolean(decodedSymbol),
  });

  const forecastQuery = useQuery({
    queryKey: ['stockForecast', decodedSymbol],
    queryFn: () => getStockForecast(decodedSymbol),
    enabled: Boolean(decodedSymbol),
  });

  const sentimentQuery = useQuery({
    queryKey: ['stockSentiment', decodedSymbol],
    queryFn: () => getStockSentiment(decodedSymbol),
    enabled: Boolean(decodedSymbol),
  });

  const recommendationQuery = useQuery({
    queryKey: ['stockRecommendation', decodedSymbol],
    queryFn: () => getStockRecommendation(decodedSymbol),
    enabled: Boolean(decodedSymbol),
  });

  const newForecastMutation = useMutation({
    mutationFn: () => refreshStockForecast(decodedSymbol),
    onSuccess: (newData) => {
      queryClient.setQueryData(['stockForecast', decodedSymbol], newData);
      queryClient.invalidateQueries({ queryKey: ['stockForecast', decodedSymbol] });
      setActiveTab('forecast');
    },
  });

  const handleRefreshAnalysis = () => {
    queryClient.invalidateQueries({ queryKey: ['stock', decodedSymbol] });
    queryClient.invalidateQueries({ queryKey: ['stocks'] });
    queryClient.invalidateQueries({ queryKey: ['stockAnalysis', decodedSymbol] });
    queryClient.invalidateQueries({ queryKey: ['stockForecast', decodedSymbol] });
    queryClient.invalidateQueries({ queryKey: ['stockSentiment', decodedSymbol] });
    queryClient.invalidateQueries({ queryKey: ['stockRecommendation', decodedSymbol] });
  };

  const stockInfo = useMemo(() => {
    const raw = stockQuery.data || {};
    const quote = matchedQuote || {};
    const stats = raw.fundamentals || raw.stats || raw.key_stats || raw;

    const latestBar = priceHistory.length > 0 ? priceHistory[priceHistory.length - 1] : null;
    const prevBar = priceHistory.length > 1 ? priceHistory[priceHistory.length - 2] : null;
    const latestClose = toFiniteNumber(latestBar?.close);
    const prevClose = toFiniteNumber(prevBar?.close);

    const currentPrice =
      toFiniteNumber(raw.current_price) ??
      toFiniteNumber(quote.current_price) ??
      toFiniteNumber(raw.price) ??
      toFiniteNumber(quote.price) ??
      toFiniteNumber(raw.last_price) ??
      toFiniteNumber(raw.close) ??
      latestClose;

    const priceChange =
      toFiniteNumber(raw.change) ??
      toFiniteNumber(quote.change) ??
      toFiniteNumber(raw.price_change) ??
      (latestClose !== null && prevClose !== null ? latestClose - prevClose : null);

    const changePercent =
      toFiniteNumber(raw.change_percent) ??
      toFiniteNumber(quote.change_percent) ??
      toFiniteNumber(raw.change_pct) ??
      toFiniteNumber(raw.pct_change) ??
      toFiniteNumber(raw.percent_change) ??
      (latestClose !== null && prevClose !== null && prevClose > 0
        ? ((latestClose - prevClose) / prevClose) * 100
        : null);

    let derivedLow = null;
    let derivedHigh = null;
    if (priceHistory.length > 0) {
      const lows = priceHistory
        .map((p) => toFiniteNumber(p.low) ?? toFiniteNumber(p.close))
        .filter((v) => v !== null);
      const highs = priceHistory
        .map((p) => toFiniteNumber(p.high) ?? toFiniteNumber(p.close))
        .filter((v) => v !== null);
      if (lows.length > 0) derivedLow = Math.min(...lows);
      if (highs.length > 0) derivedHigh = Math.max(...highs);
    }

    const week52Low =
      toFiniteNumber(stats.week_52_low) ??
      toFiniteNumber(stats.low_52w) ??
      toFiniteNumber(stats['52_week_low']) ??
      derivedLow;
    const week52High =
      toFiniteNumber(stats.week_52_high) ??
      toFiniteNumber(stats.high_52w) ??
      toFiniteNumber(stats['52_week_high']) ??
      derivedHigh;

    return {
      symbol: raw.symbol || quote.symbol || decodedSymbol,
      name: raw.name || quote.name || raw.company_name || raw.company || decodedSymbol,
      sector: raw.sector || quote.sector || raw.industry || quote.industry || 'NSE Equity',
      exchange: raw.exchange || 'NSE',
      currentPrice,
      priceChange,
      changePercent,
      marketCap: toFiniteNumber(stats.market_cap ?? raw.market_cap ?? quote.market_cap),
      peRatio: toFiniteNumber(stats.pe_ratio ?? stats.pe ?? raw.pe_ratio),
      eps: toFiniteNumber(stats.eps ?? raw.eps),
      volume: toFiniteNumber(stats.volume ?? raw.volume ?? quote.volume ?? latestBar?.volume),
      week52Low,
      week52High,
      week52RangeText:
        raw.week_52_range ||
        (week52Low !== null && week52High !== null
          ? `${formatCurrency(week52Low)} – ${formatCurrency(week52High)}`
          : '—'),
    };
  }, [stockQuery.data, matchedQuote, priceHistory, decodedSymbol]);

  const forecastSeries = useMemo(() => {
    const f = forecastQuery.data;
    if (!f) return [];
    if (Array.isArray(f)) return f;
    return f.forecast_points || f.forecast || f.predictions || f.series || f.data || [];
  }, [forecastQuery.data]);

  const forecastHistorical = useMemo(() => {
    const f = forecastQuery.data;
    if (f && !Array.isArray(f) && Array.isArray(f.historical)) {
      return f.historical;
    }
    return priceHistory;
  }, [forecastQuery.data, priceHistory]);

  const sentimentInfo = useMemo(() => {
    const s = sentimentQuery.data || {};
    const score =
      toFiniteNumber(s.score) ??
      toFiniteNumber(s.sentiment_score) ??
      toFiniteNumber(s.overall_score) ??
      0;
    const news =
      s.news || s.articles || s.items || s.headlines || [];
    return {
      score,
      label: s.overall_sentiment || s.label || s.sentiment_label,
      summary: s.summary,
      news: Array.isArray(news) ? news : [],
    };
  }, [sentimentQuery.data]);

  const recommendationInfo = useMemo(() => {
    const r =
      recommendationQuery.data ||
      (typeof stockQuery.data?.recommendation === 'object'
        ? stockQuery.data.recommendation
        : null) ||
      {};
    return {
      action:
        r.action ||
        r.recommendation ||
        (typeof stockQuery.data?.recommendation === 'string'
          ? stockQuery.data.recommendation
          : 'HOLD'),
      confidence: toFiniteNumber(r.confidence),
      targetPrice: toFiniteNumber(r.target_price ?? r.target),
      stopLoss: toFiniteNumber(r.stop_loss),
      riskLevel: r.risk_level || r.risk || 'Moderate',
      reasoning:
        r.reasoning ||
        r.rationale ||
        r.summary ||
        'Recommendation blends technical momentum, AI price forecast trajectory, and recent news sentiment.',
      disclaimer: r.disclaimer,
      factors: Array.isArray(r.factors || r.key_factors)
        ? r.factors || r.key_factors
        : [],
      updatedAt: r.updated_at || r.generated_at,
    };
  }, [recommendationQuery.data, stockQuery.data]);

  if (stockQuery.isLoading) {
    return <LoadingSpinner fullPage label={`Loading ${decodedSymbol} market intelligence...`} />;
  }

  if (stockQuery.isError) {
    return (
      <ErrorMessage
        title={`Unable to load ${decodedSymbol}`}
        error={stockQuery.error}
        onRetry={() => stockQuery.refetch()}
      />
    );
  }

  const isRefreshingAny =
    stockQuery.isFetching ||
    analysisQuery.isFetching ||
    sentimentQuery.isFetching ||
    recommendationQuery.isFetching;

  return (
    <div className="space-y-6">
      {/* Back breadcrumb */}
      <div className="flex items-center justify-between">
        <Link
          to="/stocks"
          className="inline-flex items-center gap-1.5 text-sm text-gray-400 hover:text-gray-200 transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          Back to Nifty 50 Stocks
        </Link>
      </div>

      {/* Header */}
      <section className="rounded-2xl bg-gray-900 border border-gray-800 p-5 sm:p-6 shadow-terminal">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-5">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl sm:text-3xl font-bold text-white tracking-tight">
                {stockInfo.symbol}
              </h1>
              <span className="px-2.5 py-0.5 rounded-md bg-gray-800 text-gray-300 text-xs font-medium border border-gray-700">
                {stockInfo.exchange}
              </span>
              <span className="px-2.5 py-0.5 rounded-md bg-blue-500/10 text-blue-400 text-xs font-medium border border-blue-500/20">
                {stockInfo.sector}
              </span>
              <RecommendationBadge
                action={recommendationInfo.action}
                confidence={recommendationInfo.confidence}
              />
            </div>

            <p className="text-sm sm:text-base text-gray-400">{stockInfo.name}</p>

            <div className="flex flex-wrap items-baseline gap-4 pt-1">
              <span className="text-3xl font-bold font-mono text-gray-100">
                {formatCurrency(stockInfo.currentPrice)}
              </span>

              {(stockInfo.priceChange !== null || stockInfo.changePercent !== null) && (
                <span
                  className={clsx(
                    'text-sm sm:text-base font-mono font-semibold',
                    getChangeColor(stockInfo.changePercent ?? stockInfo.priceChange)
                  )}
                >
                  {stockInfo.priceChange !== null && (
                    <>
                      {stockInfo.priceChange > 0 ? '+' : ''}
                      {formatCurrency(stockInfo.priceChange)}{' '}
                    </>
                  )}
                  {stockInfo.changePercent !== null && (
                    <span>({formatPercent(stockInfo.changePercent)})</span>
                  )}
                </span>
              )}
            </div>
          </div>

          {/* Action Buttons */}
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={handleRefreshAnalysis}
              disabled={isRefreshingAny}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gray-800 hover:bg-gray-700 disabled:opacity-60 text-gray-100 text-sm font-medium border border-gray-700 transition-colors"
            >
              <RefreshCw
                className={clsx('w-4 h-4 text-blue-400', isRefreshingAny && 'animate-spin')}
              />
              Refresh Analysis
            </button>

            <button
              type="button"
              onClick={() => newForecastMutation.mutate()}
              disabled={newForecastMutation.isPending}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-purple-600 hover:bg-purple-500 disabled:opacity-60 text-white text-sm font-medium transition-colors"
            >
              <Brain
                className={clsx('w-4 h-4', newForecastMutation.isPending && 'animate-pulse')}
              />
              {newForecastMutation.isPending
                ? 'Generating Forecast...'
                : 'Get New Forecast'}
            </button>
          </div>
        </div>

        {newForecastMutation.isError && (
          <div className="mt-4">
            <ErrorMessage
              compact
              error={newForecastMutation.error}
              onRetry={() => newForecastMutation.mutate()}
            />
          </div>
        )}
      </section>

      {/* Tabs Navigation */}
      <div className="flex items-center gap-1.5 p-1 rounded-xl bg-gray-900 border border-gray-800 overflow-x-auto">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setActiveTab(id)}
            className={clsx(
              'flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium transition-all whitespace-nowrap flex-1 justify-center sm:flex-initial',
              activeTab === id
                ? 'bg-blue-600 text-white shadow-sm'
                : 'text-gray-400 hover:text-gray-100 hover:bg-gray-800'
            )}
          >
            <Icon className="w-4 h-4" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {/* Tab Content */}
      {activeTab === 'overview' && (
        <div className="space-y-5">
          <PriceChart data={priceHistory} symbol={stockInfo.symbol} height={400} />

          {/* Key Stats Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4">
            <div className="rounded-xl bg-gray-900 border border-gray-800 p-4">
              <div className="text-xs text-gray-400">Market Cap</div>
              <div className="text-lg font-bold font-mono text-gray-100 mt-1">
                {formatCompactCurrency(stockInfo.marketCap)}
              </div>
            </div>

            <div className="rounded-xl bg-gray-900 border border-gray-800 p-4">
              <div className="text-xs text-gray-400">P/E Ratio</div>
              <div className="text-lg font-bold font-mono text-gray-100 mt-1">
                {formatNumber(stockInfo.peRatio, 2)}
              </div>
            </div>

            <div className="rounded-xl bg-gray-900 border border-gray-800 p-4">
              <div className="text-xs text-gray-400">EPS (TTM)</div>
              <div className="text-lg font-bold font-mono text-gray-100 mt-1">
                {formatCurrency(stockInfo.eps)}
              </div>
            </div>

            <div className="rounded-xl bg-gray-900 border border-gray-800 p-4">
              <div className="text-xs text-gray-400">52W Range</div>
              <div className="text-sm sm:text-base font-bold font-mono text-gray-100 mt-1.5">
                {stockInfo.week52RangeText}
              </div>
            </div>

            <div className="rounded-xl bg-gray-900 border border-gray-800 p-4 col-span-2 sm:col-span-1">
              <div className="text-xs text-gray-400">Volume</div>
              <div className="text-lg font-bold font-mono text-blue-400 mt-1">
                {formatVolume(stockInfo.volume)}
              </div>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'technical' && (
        <div>
          {analysisQuery.isLoading ? (
            <LoadingSpinner label="Calculating technical indicators..." />
          ) : analysisQuery.isError ? (
            <ErrorMessage
              title="Technical analysis unavailable"
              error={analysisQuery.error}
              onRetry={() => analysisQuery.refetch()}
            />
          ) : (
            <TechnicalIndicators
              analysis={analysisQuery.data}
              currentPrice={stockInfo.currentPrice}
            />
          )}
        </div>
      )}

      {activeTab === 'forecast' && (
        <div className="space-y-5">
          {forecastQuery.isLoading ? (
            <LoadingSpinner label="Loading AI price forecast..." />
          ) : forecastQuery.isError ? (
            <ErrorMessage
              title="Forecast unavailable"
              error={forecastQuery.error}
              onRetry={() => forecastQuery.refetch()}
            />
          ) : (
            <>
              <ForecastChart
                historical={forecastHistorical}
                forecast={forecastSeries}
                symbol={stockInfo.symbol}
                height={400}
              />

              {/* Forecast Data Table */}
              <div className="rounded-xl bg-gray-900 border border-gray-800 overflow-hidden">
                <div className="px-5 py-4 border-b border-gray-800 flex items-center justify-between">
                  <h3 className="text-base font-semibold text-gray-100">
                    Forecast Schedule
                  </h3>
                  <div className="flex items-center gap-4">
                    <span className="text-xs text-gray-400">
                      {forecastSeries.length} periods
                    </span>
                    <Link
                      to={`/forecast/${encodeURIComponent(stockInfo.symbol)}`}
                      className="text-xs font-medium text-purple-400 hover:text-purple-300"
                    >
                      Open in Forecast Studio →
                    </Link>
                  </div>
                </div>

                {forecastSeries.length === 0 ? (
                  <div className="p-8 text-center text-sm text-gray-500">
                    No forecast intervals returned.
                  </div>
                ) : (
                  <div className="overflow-x-auto max-h-96">
                    <table className="w-full text-sm text-left">
                      <thead className="bg-gray-950/80 text-xs uppercase text-gray-400 border-b border-gray-800 sticky top-0">
                        <tr>
                          <th className="px-5 py-3 font-medium">Date</th>
                          <th className="px-5 py-3 font-medium text-right">Predicted</th>
                          <th className="px-5 py-3 font-medium text-right">80% Confidence</th>
                          <th className="px-5 py-3 font-medium text-right">95% Confidence</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-800/80">
                        {forecastSeries.map((pt, idx) => {
                          const pred =
                            toFiniteNumber(pt.predicted_close) ??
                            toFiniteNumber(pt.predicted) ??
                            toFiniteNumber(pt.forecast) ??
                            toFiniteNumber(pt.yhat) ??
                            toFiniteNumber(pt.price);
                          const l80 = toFiniteNumber(pt.lower_bound_80 ?? pt.lower_80 ?? pt.ci_80_lower);
                          const u80 = toFiniteNumber(pt.upper_bound_80 ?? pt.upper_80 ?? pt.ci_80_upper);
                          const l95 = toFiniteNumber(pt.lower_bound_95 ?? pt.lower_95 ?? pt.ci_95_lower);
                          const u95 = toFiniteNumber(pt.upper_bound_95 ?? pt.upper_95 ?? pt.ci_95_upper);

                          return (
                            <tr key={pt.date || idx} className="hover:bg-gray-800/50">
                              <td className="px-5 py-3 text-gray-200 font-medium">
                                {formatDate(pt.date || pt.ds)}
                              </td>
                              <td className="px-5 py-3 text-right font-mono font-semibold text-purple-300">
                                {formatCurrency(pred)}
                              </td>
                              <td className="px-5 py-3 text-right font-mono text-gray-300">
                                {l80 !== null && u80 !== null
                                  ? `${formatCurrency(l80)} – ${formatCurrency(u80)}`
                                  : '—'}
                              </td>
                              <td className="px-5 py-3 text-right font-mono text-gray-400">
                                {l95 !== null && u95 !== null
                                  ? `${formatCurrency(l95)} – ${formatCurrency(u95)}`
                                  : '—'}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {activeTab === 'sentiment' && (
        <div>
          {sentimentQuery.isLoading ? (
            <LoadingSpinner label="Analyzing news & sentiment..." />
          ) : sentimentQuery.isError ? (
            <ErrorMessage
              title="Sentiment data unavailable"
              error={sentimentQuery.error}
              onRetry={() => sentimentQuery.refetch()}
            />
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
              <div className="lg:col-span-1 space-y-4">
                <SentimentGauge
                  score={sentimentInfo.score}
                  label={sentimentInfo.label}
                  title={`${stockInfo.symbol} Sentiment`}
                  subtitle="News & market tone score (-1 to +1)"
                />
                {sentimentInfo.summary && (
                  <div className="rounded-xl bg-gray-900 border border-gray-800 p-4 text-sm text-gray-300 leading-relaxed">
                    {sentimentInfo.summary}
                  </div>
                )}
              </div>

              <div className="lg:col-span-2 rounded-xl bg-gray-900 border border-gray-800 p-5">
                <div className="flex items-center gap-2 mb-4 pb-3 border-b border-gray-800">
                  <Newspaper className="w-5 h-5 text-blue-400" />
                  <h3 className="text-base font-semibold text-gray-100">
                    Recent News & Sentiment Signals
                  </h3>
                </div>

                {sentimentInfo.news.length === 0 ? (
                  <div className="py-10 text-center text-sm text-gray-500">
                    No recent news articles found for {stockInfo.symbol}.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {sentimentInfo.news.map((article, idx) => {
                      const artScore = toFiniteNumber(
                        article.sentiment_score ?? article.score
                      );
                      const artSentiment =
                        article.sentiment ||
                        article.label ||
                        (artScore !== null
                          ? artScore > 0.15
                            ? 'Positive'
                            : artScore < -0.15
                            ? 'Negative'
                            : 'Neutral'
                          : 'Neutral');
                      const isPos =
                        String(artSentiment).toLowerCase().includes('pos') ||
                        String(artSentiment).toLowerCase().includes('bull');
                      const isNeg =
                        String(artSentiment).toLowerCase().includes('neg') ||
                        String(artSentiment).toLowerCase().includes('bear');

                      return (
                        <div
                          key={article.id || idx}
                          className="rounded-xl bg-gray-950/70 border border-gray-800/90 hover:border-gray-700 p-4 transition-colors"
                        >
                          <div className="flex items-start justify-between gap-3">
                            <h4 className="text-sm font-semibold text-gray-100 leading-snug">
                              {article.title || article.headline}
                            </h4>
                            <span
                              className={clsx(
                                'px-2 py-0.5 rounded-full text-[11px] font-semibold border shrink-0',
                                isPos
                                  ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30'
                                  : isNeg
                                  ? 'bg-red-500/15 text-red-400 border-red-500/30'
                                  : 'bg-amber-500/15 text-amber-400 border-amber-500/30'
                              )}
                            >
                              {artSentiment}
                              {artScore !== null
                                ? ` (${artScore > 0 ? '+' : ''}${artScore.toFixed(2)})`
                                : ''}
                            </span>
                          </div>

                          {article.summary && (
                            <p className="text-xs text-gray-400 mt-2 leading-relaxed">
                              {article.summary}
                            </p>
                          )}

                          <div className="flex items-center justify-between gap-3 mt-3 text-[11px] text-gray-500">
                            <span>
                              {article.source || 'Market News'} ·{' '}
                              {formatDate(article.published_at || article.date)}
                            </span>
                            {article.url && (
                              <a
                                href={article.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300"
                              >
                                Read
                                <ExternalLink className="w-3 h-3" />
                              </a>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Recommendation Section at Bottom */}
      <section className="rounded-2xl bg-gray-900 border border-gray-800 p-5 sm:p-6 shadow-terminal">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-4 pb-4 border-b border-gray-800">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-purple-500/15 border border-purple-500/30 flex items-center justify-center">
              <Target className="w-5 h-5 text-purple-400" />
            </div>
            <div>
              <h2 className="text-base sm:text-lg font-semibold text-gray-100">
                AI Trading Recommendation
              </h2>
              <p className="text-xs text-gray-400">
                Multi-factor signal synthesis for {stockInfo.symbol}
              </p>
            </div>
          </div>

          <RecommendationBadge
            action={recommendationInfo.action}
            confidence={recommendationInfo.confidence}
            size="lg"
          />
        </div>

        {recommendationQuery.isLoading ? (
          <LoadingSpinner size="sm" label="Loading recommendation reasoning..." />
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="rounded-xl bg-gray-950 border border-gray-800 p-4">
                <div className="text-xs text-gray-400">Target Price</div>
                <div className="text-xl font-bold font-mono text-purple-300 mt-1">
                  {formatCurrency(recommendationInfo.targetPrice)}
                </div>
                {recommendationInfo.targetPrice !== null &&
                  stockInfo.currentPrice !== null &&
                  stockInfo.currentPrice > 0 && (
                    <div
                      className={clsx(
                        'text-xs font-mono mt-0.5',
                        getChangeColor(
                          recommendationInfo.targetPrice - stockInfo.currentPrice
                        )
                      )}
                    >
                      {formatPercent(
                        ((recommendationInfo.targetPrice - stockInfo.currentPrice) /
                          stockInfo.currentPrice) *
                          100
                      )}{' '}
                      implied upside
                    </div>
                  )}
              </div>

              <div className="rounded-xl bg-gray-950 border border-gray-800 p-4">
                <div className="text-xs text-gray-400">Stop Loss</div>
                <div className="text-xl font-bold font-mono text-red-400 mt-1">
                  {formatCurrency(recommendationInfo.stopLoss)}
                </div>
              </div>

              <div className="rounded-xl bg-gray-950 border border-gray-800 p-4">
                <div className="text-xs text-gray-400 flex items-center gap-1">
                  <ShieldAlert className="w-3.5 h-3.5 text-amber-400" />
                  Risk Level
                </div>
                <div className="text-xl font-bold text-gray-100 mt-1 capitalize">
                  {recommendationInfo.riskLevel}
                </div>
              </div>
            </div>

            <div className="rounded-xl bg-gray-950/70 border border-gray-800 p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2">
                AI Reasoning
              </h3>
              <p className="text-sm text-gray-200 leading-relaxed whitespace-pre-line">
                {recommendationInfo.reasoning}
              </p>

              {recommendationInfo.factors.length > 0 && (
                <ul className="mt-3 pt-3 border-t border-gray-800 grid grid-cols-1 md:grid-cols-2 gap-2">
                  {recommendationInfo.factors.map((factor, idx) => (
                    <li
                      key={idx}
                      className="flex items-start gap-2 text-xs text-gray-300"
                    >
                      <ArrowUpRight className="w-3.5 h-3.5 text-blue-400 shrink-0 mt-0.5" />
                      <span>{typeof factor === 'string' ? factor : factor.description || JSON.stringify(factor)}</span>
                    </li>
                  ))}
                </ul>
              )}

              {recommendationInfo.disclaimer && (
                <p className="mt-3 pt-3 border-t border-gray-800/80 text-[11px] text-gray-500 leading-relaxed">
                  {recommendationInfo.disclaimer}
                </p>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
