import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  ArrowRight,
  ArrowUpDown,
  Search,
  ShieldAlert,
  Target,
  X,
} from 'lucide-react';
import { clsx } from 'clsx';
import { getRecommendations, getStocks } from '../api/client';
import LoadingSpinner from '../components/LoadingSpinner';
import ErrorMessage from '../components/ErrorMessage';
import RecommendationBadge, { normalizeAction } from '../components/RecommendationBadge';
import {
  formatCurrency,
  formatPercent,
  getChangeColor,
  toFiniteNumber,
} from '../utils/formatters';

const FILTER_TABS = [
  { key: 'ALL', label: 'All' },
  { key: 'BUY', label: 'BUY' },
  { key: 'SELL', label: 'SELL' },
  { key: 'HOLD', label: 'HOLD' },
];

const SORT_OPTIONS = [
  { key: 'confidence_desc', label: 'Confidence: High → Low' },
  { key: 'confidence_asc', label: 'Confidence: Low → High' },
  { key: 'symbol_asc', label: 'Symbol: A → Z' },
  { key: 'symbol_desc', label: 'Symbol: Z → A' },
];

function normalizeRecommendation(raw) {
  const recObj =
    typeof raw.recommendation === 'object' && raw.recommendation !== null
      ? raw.recommendation
      : raw;

  const actionRaw =
    recObj.action ||
    recObj.recommendation ||
    (typeof raw.recommendation === 'string' ? raw.recommendation : null) ||
    raw.action ||
    'HOLD';

  const normalizedGroup = normalizeAction(actionRaw).includes('BUY')
    ? 'BUY'
    : normalizeAction(actionRaw).includes('SELL')
    ? 'SELL'
    : 'HOLD';

  const rawConfidence = toFiniteNumber(recObj.confidence ?? raw.confidence);
  const confidencePct =
    rawConfidence !== null
      ? rawConfidence <= 1
        ? rawConfidence * 100
        : rawConfidence
      : 0;

  return {
    symbol: raw.symbol || recObj.symbol || raw.ticker || '',
    name: raw.name || raw.company_name || recObj.company_name || '',
    price:
      toFiniteNumber(raw.current_price) ??
      toFiniteNumber(raw.price) ??
      toFiniteNumber(recObj.current_price) ??
      toFiniteNumber(recObj.price),
    action: actionRaw,
    group: normalizedGroup,
    confidence: confidencePct,
    hasConfidence: rawConfidence !== null,
    targetPrice: toFiniteNumber(recObj.target_price ?? recObj.target ?? raw.target_price),
    riskLevel: recObj.risk_level || recObj.risk || raw.risk_level || 'Moderate',
    reasoning:
      recObj.reasoning ||
      recObj.rationale ||
      recObj.summary ||
      raw.reasoning ||
      'Generated from technical momentum, AI price forecast, and market sentiment signals.',
  };
}

export default function Recommendations() {
  const [activeFilter, setActiveFilter] = useState('ALL');
  const [sortBy, setSortBy] = useState('confidence_desc');
  const [search, setSearch] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['recommendations'],
    queryFn: async () => {
      try {
        return await getRecommendations();
      } catch (err) {
        if (err.status === 404) {
          return await getStocks();
        }
        throw err;
      }
    },
  });

  const recommendations = useMemo(() => {
    const rawList = Array.isArray(data)
      ? data
      : data?.recommendations || data?.items || data?.stocks || data?.data || [];
    return rawList.map(normalizeRecommendation).filter((r) => r.symbol);
  }, [data]);

  const counts = useMemo(() => {
    const result = { ALL: recommendations.length, BUY: 0, SELL: 0, HOLD: 0 };
    for (const rec of recommendations) {
      if (rec.group === 'BUY') result.BUY += 1;
      else if (rec.group === 'SELL') result.SELL += 1;
      else result.HOLD += 1;
    }
    return result;
  }, [recommendations]);

  const filteredAndSorted = useMemo(() => {
    const q = search.trim().toLowerCase();

    const filtered = recommendations.filter((rec) => {
      const matchesTab = activeFilter === 'ALL' || rec.group === activeFilter;
      const matchesSearch =
        !q ||
        rec.symbol.toLowerCase().includes(q) ||
        rec.name.toLowerCase().includes(q) ||
        rec.reasoning.toLowerCase().includes(q);
      return matchesTab && matchesSearch;
    });

    return [...filtered].sort((a, b) => {
      switch (sortBy) {
        case 'confidence_asc':
          return a.confidence - b.confidence || a.symbol.localeCompare(b.symbol);
        case 'symbol_asc':
          return a.symbol.localeCompare(b.symbol);
        case 'symbol_desc':
          return b.symbol.localeCompare(a.symbol);
        case 'confidence_desc':
        default:
          return b.confidence - a.confidence || a.symbol.localeCompare(b.symbol);
      }
    });
  }, [recommendations, activeFilter, sortBy, search]);

  if (isLoading) {
    return <LoadingSpinner fullPage label="Loading AI stock recommendations..." />;
  }

  if (isError) {
    return (
      <ErrorMessage
        title="Unable to load recommendations"
        error={error}
        onRetry={refetch}
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Target className="w-5 h-5 text-purple-400" />
            <h2 className="text-xl font-bold text-gray-100">
              AI Trading Recommendations
            </h2>
          </div>
          <p className="text-sm text-gray-400 mt-0.5">
            Actionable signals across Nifty 50 stocks ranked by model confidence
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Search */}
          <div className="relative flex-1 sm:w-60">
            <Search className="w-4 h-4 text-gray-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter symbol or keyword..."
              className="w-full pl-9 pr-8 py-2 rounded-xl bg-gray-900 border border-gray-800 text-sm text-gray-100 placeholder-gray-500 focus:outline-none focus:border-blue-500"
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch('')}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300"
                aria-label="Clear filter"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          {/* Sort Select */}
          <div className="flex items-center gap-2 bg-gray-900 border border-gray-800 rounded-xl px-3 py-2">
            <ArrowUpDown className="w-4 h-4 text-gray-400 shrink-0" />
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="bg-transparent text-sm text-gray-200 focus:outline-none cursor-pointer"
              aria-label="Sort recommendations"
            >
              {SORT_OPTIONS.map((opt) => (
                <option key={opt.key} value={opt.key} className="bg-gray-900">
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Filter Tabs */}
      <div className="flex flex-wrap items-center gap-2">
        {FILTER_TABS.map((tab) => {
          const isActive = activeFilter === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => setActiveFilter(tab.key)}
              className={clsx(
                'inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold border transition-all',
                isActive
                  ? tab.key === 'BUY'
                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
                    : tab.key === 'SELL'
                    ? 'bg-red-500/15 text-red-300 border-red-500/40'
                    : tab.key === 'HOLD'
                    ? 'bg-amber-500/15 text-amber-300 border-amber-500/40'
                    : 'bg-blue-600 text-white border-blue-500'
                  : 'bg-gray-900 text-gray-400 border-gray-800 hover:bg-gray-800 hover:text-gray-200'
              )}
            >
              <span>{tab.label}</span>
              <span
                className={clsx(
                  'px-1.5 py-0.5 rounded-md text-xs font-mono',
                  isActive ? 'bg-black/25' : 'bg-gray-800 text-gray-400'
                )}
              >
                {counts[tab.key]}
              </span>
            </button>
          );
        })}
      </div>

      {/* Grid of Recommendation Cards */}
      {filteredAndSorted.length === 0 ? (
        <div className="rounded-xl bg-gray-900 border border-gray-800 p-12 text-center text-gray-500">
          No recommendations match the current filter.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {filteredAndSorted.map((rec) => {
            const impliedReturn =
              rec.targetPrice !== null && rec.price !== null && rec.price > 0
                ? ((rec.targetPrice - rec.price) / rec.price) * 100
                : null;

            return (
              <Link
                key={rec.symbol}
                to={`/stocks/${encodeURIComponent(rec.symbol)}`}
                className="group rounded-xl bg-gray-900 hover:bg-gray-800/80 border border-gray-800 hover:border-gray-700 p-5 transition-all duration-200 flex flex-col justify-between gap-4 shadow-terminal"
              >
                <div className="space-y-3">
                  {/* Top Row */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-lg font-bold text-gray-100 group-hover:text-blue-400 transition-colors">
                          {rec.symbol}
                        </span>
                      </div>
                      {rec.name && (
                        <p className="text-xs text-gray-400 truncate mt-0.5">
                          {rec.name}
                        </p>
                      )}
                    </div>
                    <RecommendationBadge
                      action={rec.action}
                      confidence={rec.hasConfidence ? rec.confidence : null}
                      size="md"
                    />
                  </div>

                  {/* Metrics Box */}
                  <div className="grid grid-cols-3 gap-2 rounded-xl bg-gray-950/80 border border-gray-800/80 p-3">
                    <div>
                      <span className="text-[11px] text-gray-500 block">Price</span>
                      <span className="text-sm font-mono font-semibold text-gray-100">
                        {formatCurrency(rec.price)}
                      </span>
                    </div>

                    <div>
                      <span className="text-[11px] text-gray-500 block">Target</span>
                      <span className="text-sm font-mono font-semibold text-purple-300">
                        {formatCurrency(rec.targetPrice)}
                      </span>
                      {impliedReturn !== null && (
                        <span
                          className={clsx(
                            'block text-[10px] font-mono',
                            getChangeColor(impliedReturn)
                          )}
                        >
                          {formatPercent(impliedReturn)}
                        </span>
                      )}
                    </div>

                    <div>
                      <span className="text-[11px] text-gray-500 flex items-center gap-1">
                        <ShieldAlert className="w-3 h-3 text-amber-400" />
                        Risk
                      </span>
                      <span className="text-sm font-medium text-gray-200 capitalize block mt-0.5">
                        {rec.riskLevel}
                      </span>
                    </div>
                  </div>

                  {/* Confidence Bar */}
                  {rec.hasConfidence && (
                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-gray-400">Model Confidence</span>
                        <span className="font-mono font-semibold text-gray-200">
                          {Math.round(rec.confidence)}%
                        </span>
                      </div>
                      <div className="h-1.5 w-full rounded-full bg-gray-800 overflow-hidden">
                        <div
                          className={clsx(
                            'h-full rounded-full transition-all duration-300',
                            rec.group === 'BUY'
                              ? 'bg-emerald-500'
                              : rec.group === 'SELL'
                              ? 'bg-red-500'
                              : 'bg-amber-500'
                          )}
                          style={{
                            width: `${Math.max(0, Math.min(100, rec.confidence))}%`,
                          }}
                        />
                      </div>
                    </div>
                  )}

                  {/* Reasoning Excerpt */}
                  <p className="text-xs text-gray-400 line-clamp-3 leading-relaxed">
                    {rec.reasoning}
                  </p>
                </div>

                <div className="pt-2 border-t border-gray-800/80 flex items-center justify-between text-xs font-medium text-blue-400 group-hover:text-blue-300">
                  <span>View full analysis</span>
                  <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" />
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
