import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Database,
  RefreshCw,
  Sparkles,
  TrendingDown,
  TrendingUp,
} from 'lucide-react';
import { clsx } from 'clsx';
import { getDashboardSummary, getStockRecommendation, triggerBatchIngestion } from '../api/client';
import LoadingSpinner from '../components/LoadingSpinner';
import ErrorMessage from '../components/ErrorMessage';
import RecommendationBadge from '../components/RecommendationBadge';
import SentimentGauge from '../components/charts/SentimentGauge';
import {
  formatCurrency,
  formatDateTime,
  formatNumber,
  formatPercent,
  getChangeColor,
  toFiniteNumber,
} from '../utils/formatters';

function StockMoverRow({ item }) {
  const symbol = item.symbol || item.ticker || '—';
  const name = item.name || item.company_name || item.company || '';
  const price =
    toFiniteNumber(item.current_price) ??
    toFiniteNumber(item.price) ??
    toFiniteNumber(item.close);
  const changePct =
    toFiniteNumber(item.change_percent) ??
    toFiniteNumber(item.change_pct) ??
    toFiniteNumber(item.pct_change) ??
    0;

  return (
    <Link
      to={`/stocks/${encodeURIComponent(symbol)}`}
      className="flex items-center justify-between gap-3 px-3 py-2.5 rounded-lg hover:bg-gray-800/80 transition-colors group"
    >
      <div className="min-w-0">
        <div className="font-semibold text-sm text-gray-100 group-hover:text-blue-400 transition-colors">
          {symbol}
        </div>
        {name && (
          <div className="text-xs text-gray-500 truncate max-w-[160px]">{name}</div>
        )}
      </div>
      <div className="text-right shrink-0">
        <div className="text-sm font-mono font-medium text-gray-200">
          {formatCurrency(price)}
        </div>
        <div
          className={clsx(
            'text-xs font-mono font-semibold',
            getChangeColor(changePct)
          )}
        >
          {formatPercent(changePct)}
        </div>
      </div>
    </Link>
  );
}

function parseSentimentScoreFromLabel(label) {
  if (!label) return 0;
  const s = String(label).toLowerCase();
  if (s.includes('very') && s.includes('bull')) return 0.75;
  if (s.includes('very') && s.includes('bear')) return -0.75;
  if (s.includes('slight') && s.includes('bull')) return 0.25;
  if (s.includes('slight') && s.includes('bear')) return -0.25;
  if (s.includes('bull') || s.includes('positive')) return 0.45;
  if (s.includes('bear') || s.includes('negative')) return -0.45;
  return 0;
}

export default function Dashboard() {
  const queryClient = useQueryClient();
  const [ingestionNotice, setIngestionNotice] = useState(null);

  const {
    data,
    isLoading,
    isFetching,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ['dashboard'],
    queryFn: getDashboardSummary,
  });

  const batchMutation = useMutation({
    mutationFn: () => triggerBatchIngestion(),
    onSuccess: (res) => {
      const msg =
        res?.message ||
        res?.status ||
        'Batch ingestion triggered successfully.';
      setIngestionNotice({ type: 'success', text: msg });
      queryClient.invalidateQueries({ queryKey: ['dashboard'] });
      queryClient.invalidateQueries({ queryKey: ['stocks'] });
      queryClient.invalidateQueries({ queryKey: ['recommendations'] });
    },
    onError: (err) => {
      setIngestionNotice({
        type: 'error',
        text: err?.message || 'Batch ingestion failed.',
      });
    },
  });

  const summary = useMemo(() => {
    const raw = data || {};
    const indexInfo =
      raw.nifty_50 || raw.nifty50 || raw.index || raw.market_index || raw.market || {};

    const niftyValue =
      toFiniteNumber(raw.nifty50_value) ??
      toFiniteNumber(indexInfo.value) ??
      toFiniteNumber(indexInfo.price) ??
      toFiniteNumber(indexInfo.current_price) ??
      toFiniteNumber(indexInfo.last_price) ??
      toFiniteNumber(raw.nifty_value);

    const niftyChange =
      toFiniteNumber(indexInfo.change) ??
      toFiniteNumber(indexInfo.points_change) ??
      toFiniteNumber(raw.nifty_change);

    const niftyChangePct =
      toFiniteNumber(raw.nifty50_change) ??
      toFiniteNumber(indexInfo.change_percent) ??
      toFiniteNumber(indexInfo.change_pct) ??
      toFiniteNumber(indexInfo.pct_change) ??
      toFiniteNumber(raw.nifty_change_percent);

    const topGainers = Array.isArray(raw.top_gainers)
      ? raw.top_gainers
      : Array.isArray(raw.gainers)
      ? raw.gainers
      : [];

    const topLosers = Array.isArray(raw.top_losers)
      ? raw.top_losers
      : Array.isArray(raw.losers)
      ? raw.losers
      : [];

    const sentimentObj =
      raw.market_sentiment && typeof raw.market_sentiment === 'object'
        ? raw.market_sentiment
        : raw.sentiment && typeof raw.sentiment === 'object'
        ? raw.sentiment
        : {};

    const sentimentLabel =
      sentimentObj.label ||
      (typeof raw.market_sentiment === 'string' ? raw.market_sentiment : null) ||
      raw.sentiment_label;

    const sentimentScore =
      toFiniteNumber(sentimentObj.score) ??
      toFiniteNumber(sentimentObj.average_score) ??
      toFiniteNumber(raw.market_sentiment) ??
      toFiniteNumber(raw.sentiment_score) ??
      parseSentimentScoreFromLabel(sentimentLabel);

    const topRecommendations = (
      Array.isArray(raw.top_recommendations)
        ? raw.top_recommendations
        : Array.isArray(raw.recommendations)
        ? raw.recommendations
        : []
    ).slice(0, 4);

    const sectorPerformance =
      raw.sector_performance && typeof raw.sector_performance === 'object'
        ? Object.entries(raw.sector_performance)
        : [];

    return {
      niftyValue,
      niftyChange,
      niftyChangePct,
      updatedAt: raw.timestamp || raw.updated_at || raw.last_updated || indexInfo.updated_at,
      totalStocks: raw.total_stocks || raw.stock_count || 50,
      advances: raw.advances ?? sentimentObj.advances,
      declines: raw.declines ?? sentimentObj.declines,
      topGainers: topGainers.slice(0, 5),
      topLosers: topLosers.slice(0, 5),
      sentimentScore,
      sentimentLabel,
      topRecommendations,
      sectorPerformance,
    };
  }, [data]);

  const featuredSymbols = useMemo(() => {
    if (summary.topRecommendations.length > 0) return [];
    const combined = [...summary.topGainers.slice(0, 2), ...summary.topLosers.slice(0, 2)];
    const unique = [];
    const seen = new Set();
    for (const s of combined) {
      if (s?.symbol && !seen.has(s.symbol)) {
        seen.add(s.symbol);
        unique.push(s);
      }
    }
    return unique;
  }, [summary.topRecommendations.length, summary.topGainers, summary.topLosers]);

  const fallbackRecsQuery = useQuery({
    queryKey: ['dashboardTopRecs', featuredSymbols.map((s) => s.symbol)],
    enabled: featuredSymbols.length > 0,
    queryFn: async () => {
      const results = await Promise.allSettled(
        featuredSymbols.map((s) => getStockRecommendation(s.symbol))
      );
      return results
        .map((res, idx) => {
          if (res.status !== 'fulfilled' || !res.value) return null;
          return {
            ...res.value,
            current_price: featuredSymbols[idx]?.current_price,
          };
        })
        .filter(Boolean);
    },
  });

  const displayRecommendations =
    summary.topRecommendations.length > 0
      ? summary.topRecommendations
      : fallbackRecsQuery.data || [];

  const handleRefresh = () => {
    setIngestionNotice(null);
    refetch();
  };

  if (isLoading) {
    return <LoadingSpinner fullPage label="Loading Nifty 50 market overview..." />;
  }

  if (isError) {
    return (
      <ErrorMessage
        title="Unable to load market dashboard"
        error={error}
        onRetry={refetch}
      />
    );
  }

  const niftyPositive = (summary.niftyChangePct ?? summary.niftyChange ?? 0) >= 0;

  return (
    <div className="space-y-6">
      {/* Market Summary Header */}
      <section className="rounded-2xl bg-gradient-to-br from-gray-900 via-gray-900 to-gray-900/80 border border-gray-800 p-5 sm:p-6 shadow-terminal">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-5">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="px-2.5 py-1 rounded-md bg-blue-500/15 text-blue-400 border border-blue-500/30 text-xs font-semibold tracking-wide">
                NSE · NIFTY 50
              </span>
              {summary.updatedAt && (
                <span className="text-xs text-gray-400">
                  Updated {formatDateTime(summary.updatedAt)}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-baseline gap-4 pt-1">
              <div className="text-3xl sm:text-4xl font-bold font-mono text-white tracking-tight">
                {summary.niftyValue !== null
                  ? formatNumber(summary.niftyValue, 2)
                  : '—'}
              </div>

              {(summary.niftyChange !== null || summary.niftyChangePct !== null) && (
                <div
                  className={clsx(
                    'inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-sm font-mono font-semibold border',
                    niftyPositive
                      ? 'bg-emerald-500/10 text-green-400 border-emerald-500/25'
                      : 'bg-red-500/10 text-red-400 border-red-500/25'
                  )}
                >
                  {niftyPositive ? (
                    <ArrowUpRight className="w-4 h-4" />
                  ) : (
                    <ArrowDownRight className="w-4 h-4" />
                  )}
                  {summary.niftyChange !== null && (
                    <span>
                      {summary.niftyChange > 0 ? '+' : ''}
                      {formatNumber(summary.niftyChange, 2)}
                    </span>
                  )}
                  {summary.niftyChangePct !== null && (
                    <span>({formatPercent(summary.niftyChangePct)})</span>
                  )}
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-4 text-xs text-gray-400 pt-1">
              <span>Universe: {summary.totalStocks} Constituents</span>
              {summary.advances !== undefined && summary.declines !== undefined && (
                <span>
                  Breadth:{' '}
                  <span className="text-green-400 font-mono">
                    {summary.advances} Adv
                  </span>{' '}
                  /{' '}
                  <span className="text-red-400 font-mono">
                    {summary.declines} Dec
                  </span>
                </span>
              )}
            </div>
          </div>

          {/* Quick Actions */}
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={handleRefresh}
              disabled={isFetching}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gray-800 hover:bg-gray-700 disabled:opacity-60 text-gray-100 text-sm font-medium border border-gray-700 transition-colors"
            >
              <RefreshCw
                className={clsx('w-4 h-4 text-blue-400', isFetching && 'animate-spin')}
              />
              Refresh Data
            </button>

            <button
              type="button"
              onClick={() => batchMutation.mutate()}
              disabled={batchMutation.isPending}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-60 text-white text-sm font-medium transition-colors shadow-sm"
            >
              <Database
                className={clsx('w-4 h-4', batchMutation.isPending && 'animate-pulse')}
              />
              {batchMutation.isPending
                ? 'Running Ingestion...'
                : 'Run Batch Ingestion'}
            </button>
          </div>
        </div>

        {ingestionNotice && (
          <div
            className={clsx(
              'mt-4 px-4 py-2.5 rounded-lg border text-sm flex items-center gap-2',
              ingestionNotice.type === 'success'
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                : 'bg-red-500/10 border-red-500/30 text-red-300'
            )}
          >
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{ingestionNotice.text}</span>
          </div>
        )}
      </section>

      {/* 3 Cards Row: Top Gainers, Top Losers, Market Sentiment */}
      <section className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Top Gainers */}
        <div className="rounded-xl bg-gray-900 border border-gray-800 p-4 sm:p-5 flex flex-col">
          <div className="flex items-center justify-between mb-3 pb-2.5 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-lg bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center">
                <TrendingUp className="w-4 h-4 text-green-400" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-gray-100">Top Gainers</h2>
                <p className="text-[11px] text-gray-500">Strongest daily performers</p>
              </div>
            </div>
            <Link
              to="/stocks"
              className="text-xs text-blue-400 hover:text-blue-300 font-medium"
            >
              View all
            </Link>
          </div>

          {summary.topGainers.length === 0 ? (
            <div className="flex-1 flex items-center justify-center py-8 text-sm text-gray-500">
              No gainers data available
            </div>
          ) : (
            <div className="divide-y divide-gray-800/50 space-y-0.5">
              {summary.topGainers.map((item, idx) => (
                <StockMoverRow key={item.symbol || idx} item={item} />
              ))}
            </div>
          )}
        </div>

        {/* Top Losers */}
        <div className="rounded-xl bg-gray-900 border border-gray-800 p-4 sm:p-5 flex flex-col">
          <div className="flex items-center justify-between mb-3 pb-2.5 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-lg bg-red-500/10 border border-red-500/20 flex items-center justify-center">
                <TrendingDown className="w-4 h-4 text-red-400" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-gray-100">Top Losers</h2>
                <p className="text-[11px] text-gray-500">Weakest daily performers</p>
              </div>
            </div>
            <Link
              to="/stocks"
              className="text-xs text-blue-400 hover:text-blue-300 font-medium"
            >
              View all
            </Link>
          </div>

          {summary.topLosers.length === 0 ? (
            <div className="flex-1 flex items-center justify-center py-8 text-sm text-gray-500">
              No losers data available
            </div>
          ) : (
            <div className="divide-y divide-gray-800/50 space-y-0.5">
              {summary.topLosers.map((item, idx) => (
                <StockMoverRow key={item.symbol || idx} item={item} />
              ))}
            </div>
          )}
        </div>

        {/* Market Sentiment Gauge */}
        <SentimentGauge
          score={summary.sentimentScore}
          label={summary.sentimentLabel}
          title="Market Sentiment"
          subtitle="Composite AI news & social tone"
          compact
        />
      </section>

      {/* Top Recommendations Section */}
      <section className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Sparkles className="w-5 h-5 text-purple-400" />
            <div>
              <h2 className="text-lg font-semibold text-gray-100">
                Top AI Recommendations
              </h2>
              <p className="text-xs text-gray-400">
                Highest-conviction signals combining technicals, forecast & sentiment
              </p>
            </div>
          </div>

          <Link
            to="/recommendations"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-blue-400 hover:text-blue-300 transition-colors"
          >
            All recommendations
            <ArrowRight className="w-4 h-4" />
          </Link>
        </div>

        {displayRecommendations.length === 0 ? (
          <div className="rounded-xl bg-gray-900 border border-gray-800 p-8 text-center text-sm text-gray-500">
            {fallbackRecsQuery.isLoading
              ? 'Loading AI recommendations...'
              : 'No recommendations generated yet. Run batch ingestion or inspect individual stocks.'}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            {displayRecommendations.map((rec, idx) => {
              const symbol = rec.symbol || rec.ticker || '—';
              const price =
                toFiniteNumber(rec.current_price) ??
                toFiniteNumber(rec.price);
              const target =
                toFiniteNumber(rec.target_price) ?? toFiniteNumber(rec.target);
              const confidence = toFiniteNumber(rec.confidence);
              const action = rec.action || rec.recommendation || 'HOLD';
              const reasoning =
                rec.reasoning || rec.summary || rec.rationale || '';

              return (
                <Link
                  key={symbol + idx}
                  to={`/stocks/${encodeURIComponent(symbol)}`}
                  className="group rounded-xl bg-gray-900 hover:bg-gray-800/80 border border-gray-800 hover:border-gray-700 p-4 transition-all duration-200 flex flex-col justify-between gap-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-bold text-gray-100 group-hover:text-blue-400 transition-colors">
                        {symbol}
                      </div>
                      <div className="text-xs text-gray-400 truncate">
                        {rec.name || rec.company_name || 'NSE Equity'}
                      </div>
                    </div>
                    <RecommendationBadge
                      action={action}
                      confidence={confidence}
                      size="sm"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2 rounded-lg bg-gray-950/70 border border-gray-800/80 p-2.5 text-xs">
                    <div>
                      <span className="text-gray-500 block">Current</span>
                      <span className="font-mono font-semibold text-gray-200">
                        {formatCurrency(price)}
                      </span>
                    </div>
                    <div className="text-right">
                      <span className="text-gray-500 block">Target</span>
                      <span className="font-mono font-semibold text-purple-300">
                        {formatCurrency(target)}
                      </span>
                    </div>
                  </div>

                  {reasoning && (
                    <p className="text-xs text-gray-400 line-clamp-2 leading-relaxed">
                      {reasoning}
                    </p>
                  )}
                </Link>
              );
            })}
          </div>
        )}
      </section>

      {/* Sector Performance */}
      {summary.sectorPerformance.length > 0 && (
        <section className="rounded-xl bg-gray-900 border border-gray-800 p-5">
          <h2 className="text-sm font-semibold text-gray-100 mb-3">
            Sector Performance
          </h2>
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3">
            {summary.sectorPerformance.map(([sector, pct]) => (
              <div
                key={sector}
                className="rounded-lg bg-gray-950/70 border border-gray-800 px-3 py-2.5 flex items-center justify-between gap-2"
              >
                <span className="text-xs text-gray-300 truncate" title={sector}>
                  {sector}
                </span>
                <span
                  className={clsx(
                    'text-xs font-mono font-semibold shrink-0',
                    getChangeColor(pct)
                  )}
                >
                  {formatPercent(pct)}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
