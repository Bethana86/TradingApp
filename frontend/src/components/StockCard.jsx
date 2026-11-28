import React, { useId } from 'react';
import { useNavigate } from 'react-router-dom';
import { Area, AreaChart, ResponsiveContainer } from 'recharts';
import { TrendingDown, TrendingUp } from 'lucide-react';
import { clsx } from 'clsx';
import RecommendationBadge from './RecommendationBadge';
import {
  formatCurrency,
  formatPercent,
  formatVolume,
  getChangeColor,
  toFiniteNumber,
} from '../utils/formatters';

function normalizeSparkline(rawSeries) {
  if (!Array.isArray(rawSeries) || rawSeries.length === 0) return [];
  return rawSeries
    .map((point, index) => {
      if (typeof point === 'number') {
        return { index, value: point };
      }
      const val =
        toFiniteNumber(point?.close) ??
        toFiniteNumber(point?.price) ??
        toFiniteNumber(point?.value);
      return val !== null ? { index, value: val } : null;
    })
    .filter(Boolean);
}

export default function StockCard({ stock, onClick, className = '' }) {
  const navigate = useNavigate();
  const gradientId = useId().replace(/:/g, '');

  if (!stock) return null;

  const symbol = stock.symbol || stock.ticker || '—';
  const name = stock.name || stock.company_name || stock.company || '';
  const price =
    toFiniteNumber(stock.current_price) ??
    toFiniteNumber(stock.price) ??
    toFiniteNumber(stock.last_price) ??
    toFiniteNumber(stock.close);

  const changePercent =
    toFiniteNumber(stock.change_percent) ??
    toFiniteNumber(stock.change_pct) ??
    toFiniteNumber(stock.pct_change) ??
    toFiniteNumber(stock.percent_change) ??
    0;

  const volume = toFiniteNumber(stock.volume);
  const recommendation =
    stock.recommendation?.action ||
    (typeof stock.recommendation === 'string' ? stock.recommendation : null) ||
    stock.action;

  const sparkData = normalizeSparkline(
    stock.sparkline || stock.mini_chart || stock.recent_prices || stock.prices
  );

  const isPositive = changePercent >= 0;
  const strokeColor = isPositive ? '#10B981' : '#EF4444';

  const handleClick = () => {
    if (onClick) {
      onClick(stock);
    } else if (symbol && symbol !== '—') {
      navigate(`/stocks/${encodeURIComponent(symbol)}`);
    }
  };

  return (
    <div
      onClick={handleClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          handleClick();
        }
      }}
      className={clsx(
        'group rounded-xl bg-gray-900 hover:bg-gray-800/80 border border-gray-800 hover:border-gray-700 p-4 transition-all duration-200 cursor-pointer flex flex-col justify-between gap-3',
        className
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-bold text-gray-100 tracking-tight group-hover:text-blue-400 transition-colors">
              {symbol}
            </span>
            {recommendation && (
              <RecommendationBadge
                action={recommendation}
                size="sm"
                showIcon={false}
              />
            )}
          </div>
          {name && (
            <p className="text-xs text-gray-400 truncate mt-0.5" title={name}>
              {name}
            </p>
          )}
        </div>
        <div
          className={clsx(
            'inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold font-mono shrink-0',
            isPositive
              ? 'bg-emerald-500/10 text-green-400'
              : 'bg-red-500/10 text-red-400'
          )}
        >
          {isPositive ? (
            <TrendingUp className="w-3 h-3" />
          ) : (
            <TrendingDown className="w-3 h-3" />
          )}
          {formatPercent(changePercent)}
        </div>
      </div>

      <div className="flex items-end justify-between gap-3">
        <div>
          <div className="text-lg font-bold font-mono text-gray-100">
            {formatCurrency(price)}
          </div>
          {volume !== null ? (
            <div className="text-[11px] text-gray-500 mt-0.5">
              Vol: <span className="text-gray-400 font-mono">{formatVolume(volume)}</span>
            </div>
          ) : (
            <div className={clsx('text-[11px] font-medium mt-0.5', getChangeColor(changePercent))}>
              {isPositive ? 'Bullish move' : 'Bearish move'}
            </div>
          )}
        </div>

        <div className="w-24 h-11 shrink-0">
          {sparkData.length > 1 ? (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={sparkData} margin={{ top: 2, right: 2, bottom: 2, left: 2 }}>
                <defs>
                  <linearGradient id={`spark-${gradientId}`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor={strokeColor} stopOpacity={0.35} />
                    <stop offset="95%" stopColor={strokeColor} stopOpacity={0} />
                  </linearGradient>
                </defs>
                <Area
                  type="monotone"
                  dataKey="value"
                  stroke={strokeColor}
                  strokeWidth={1.75}
                  fill={`url(#spark-${gradientId})`}
                  isAnimationActive={false}
                  dot={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <div className="w-full h-full flex items-end justify-end">
              <div
                className={clsx(
                  'w-full h-0.5 rounded-full opacity-40',
                  isPositive ? 'bg-emerald-500' : 'bg-red-500'
                )}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
