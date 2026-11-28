import React, { useId, useMemo, useState } from 'react';
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { clsx } from 'clsx';
import {
  formatCurrency,
  formatDate,
  formatPercent,
  formatVolume,
  parseDateSafe,
  toFiniteNumber,
} from '../../utils/formatters';

const TIME_RANGES = [
  { key: '1W', label: '1W', days: 7 },
  { key: '1M', label: '1M', days: 30 },
  { key: '3M', label: '3M', days: 90 },
  { key: '6M', label: '6M', days: 180 },
  { key: '1Y', label: '1Y', days: 365 },
];

function PriceTooltip({ active, payload }) {
  if (!active || !payload || payload.length === 0) return null;
  const point = payload[0]?.payload;
  if (!point) return null;

  return (
    <div className="rounded-xl bg-gray-900/95 backdrop-blur-md border border-gray-700 px-3.5 py-2.5 shadow-terminal text-xs space-y-1.5 min-w-[175px]">
      <div className="font-semibold text-gray-200 border-b border-gray-800 pb-1">
        {formatDate(point.rawDate || point.date)}
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="text-gray-400">Close</span>
        <span className="font-mono font-semibold text-gray-100">
          {formatCurrency(point.close)}
        </span>
      </div>
      {point.open !== null && (
        <div className="flex items-center justify-between gap-4">
          <span className="text-gray-400">Open</span>
          <span className="font-mono text-gray-300">{formatCurrency(point.open)}</span>
        </div>
      )}
      {point.high !== null && point.low !== null && (
        <div className="flex items-center justify-between gap-4">
          <span className="text-gray-400">Range</span>
          <span className="font-mono text-gray-300">
            {formatCurrency(point.low)} – {formatCurrency(point.high)}
          </span>
        </div>
      )}
      {point.volume !== null && (
        <div className="flex items-center justify-between gap-4 pt-0.5 border-t border-gray-800/80">
          <span className="text-gray-400">Volume</span>
          <span className="font-mono text-blue-400">{formatVolume(point.volume)}</span>
        </div>
      )}
    </div>
  );
}

export default function PriceChart({
  data = [],
  symbol = '',
  defaultRange = '3M',
  onRangeChange,
  height = 380,
  className = '',
}) {
  const [selectedRange, setSelectedRange] = useState(defaultRange);
  const gradientId = useId().replace(/:/g, '');

  const normalizedData = useMemo(() => {
    if (!Array.isArray(data)) return [];
    return data
      .map((item) => {
        const rawDate = item.date || item.timestamp || item.time || item.datetime;
        const parsedDate = parseDateSafe(rawDate);
        const close =
          toFiniteNumber(item.close) ??
          toFiniteNumber(item.price) ??
          toFiniteNumber(item.adj_close) ??
          toFiniteNumber(item.value);

        if (close === null) return null;

        return {
          rawDate,
          timestamp: parsedDate ? parsedDate.getTime() : 0,
          label: parsedDate ? formatDate(parsedDate, 'dd MMM') : String(rawDate || ''),
          close,
          open: toFiniteNumber(item.open),
          high: toFiniteNumber(item.high),
          low: toFiniteNumber(item.low),
          volume: toFiniteNumber(item.volume),
        };
      })
      .filter(Boolean)
      .sort((a, b) => a.timestamp - b.timestamp);
  }, [data]);

  const filteredData = useMemo(() => {
    if (normalizedData.length === 0) return [];
    const rangeCfg = TIME_RANGES.find((r) => r.key === selectedRange);
    if (!rangeCfg) return normalizedData;

    const latestTs = normalizedData[normalizedData.length - 1].timestamp;
    if (!latestTs) {
      const approxPoints = Math.min(normalizedData.length, rangeCfg.days);
      return normalizedData.slice(-approxPoints);
    }

    const cutoff = latestTs - rangeCfg.days * 24 * 60 * 60 * 1000;
    const sliced = normalizedData.filter((pt) => pt.timestamp >= cutoff);
    return sliced.length >= 2 ? sliced : normalizedData.slice(-Math.min(normalizedData.length, 7));
  }, [normalizedData, selectedRange]);

  const { isPositive, rangeChangePct, hasVolume, priceDomain } = useMemo(() => {
    if (filteredData.length === 0) {
      return {
        isPositive: true,
        rangeChangePct: 0,
        hasVolume: false,
        priceDomain: ['auto', 'auto'],
      };
    }

    const first = filteredData[0].close;
    const last = filteredData[filteredData.length - 1].close;
    const pct = first > 0 ? ((last - first) / first) * 100 : 0;

    let minPrice = Infinity;
    let maxPrice = -Infinity;
    let volFound = false;

    for (const pt of filteredData) {
      if (pt.close < minPrice) minPrice = pt.close;
      if (pt.close > maxPrice) maxPrice = pt.close;
      if (pt.volume !== null && pt.volume > 0) volFound = true;
    }

    const span = maxPrice - minPrice || maxPrice * 0.02 || 1;
    const bottomPad = volFound ? span * 0.25 : span * 0.08;
    const topPad = span * 0.08;

    return {
      isPositive: last >= first,
      rangeChangePct: pct,
      hasVolume: volFound,
      priceDomain: [Math.max(0, minPrice - bottomPad), maxPrice + topPad],
    };
  }, [filteredData]);

  const strokeColor = isPositive ? '#10B981' : '#EF4444';

  const handleRangeSelect = (rangeKey) => {
    setSelectedRange(rangeKey);
    onRangeChange?.(rangeKey);
  };

  return (
    <div
      className={clsx(
        'rounded-xl bg-gray-900 border border-gray-800 p-4 sm:p-5',
        className
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-3">
          <h3 className="text-sm sm:text-base font-semibold text-gray-100">
            {symbol ? `${symbol} Price History` : 'Price History'}
          </h3>
          {filteredData.length >= 2 && (
            <span
              className={clsx(
                'px-2 py-0.5 rounded text-xs font-mono font-semibold',
                isPositive
                  ? 'bg-emerald-500/10 text-green-400'
                  : 'bg-red-500/10 text-red-400'
              )}
            >
              {selectedRange}: {formatPercent(rangeChangePct)}
            </span>
          )}
        </div>

        <div className="inline-flex items-center rounded-lg bg-gray-950 border border-gray-800 p-1 gap-0.5">
          {TIME_RANGES.map((range) => (
            <button
              key={range.key}
              type="button"
              onClick={() => handleRangeSelect(range.key)}
              className={clsx(
                'px-2.5 py-1 rounded-md text-xs font-semibold transition-colors',
                selectedRange === range.key
                  ? 'bg-blue-600 text-white'
                  : 'text-gray-400 hover:text-gray-200 hover:bg-gray-800'
              )}
            >
              {range.label}
            </button>
          ))}
        </div>
      </div>

      {filteredData.length === 0 ? (
        <div
          className="flex items-center justify-center text-sm text-gray-500 border border-dashed border-gray-800 rounded-lg"
          style={{ height }}
        >
          No historical price data available for {symbol || 'this stock'}.
        </div>
      ) : (
        <div style={{ width: '100%', height }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={filteredData}
              margin={{ top: 10, right: 8, left: 0, bottom: 0 }}
            >
              <defs>
                <linearGradient id={`priceGrad-${gradientId}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={strokeColor} stopOpacity={0.32} />
                  <stop offset="90%" stopColor={strokeColor} stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#1F2937" vertical={false} />
              <XAxis
                dataKey="label"
                stroke="#6B7280"
                tick={{ fill: '#9CA3AF', fontSize: 11 }}
                tickLine={false}
                axisLine={{ stroke: '#1F2937' }}
                minTickGap={28}
              />
              <YAxis
                yAxisId="price"
                orientation="right"
                domain={priceDomain}
                stroke="#6B7280"
                tick={{ fill: '#9CA3AF', fontSize: 11 }}
                tickLine={false}
                axisLine={false}
                width={72}
                tickFormatter={(val) => `₹${Math.round(val).toLocaleString('en-IN')}`}
              />
              {hasVolume && (
                <YAxis
                  yAxisId="volume"
                  orientation="left"
                  hide
                  domain={[0, (dataMax) => (dataMax || 1) * 4.5]}
                />
              )}
              <Tooltip content={<PriceTooltip />} />
              {hasVolume && (
                <Bar
                  yAxisId="volume"
                  dataKey="volume"
                  fill="#3B82F6"
                  fillOpacity={0.22}
                  radius={[2, 2, 0, 0]}
                  barSize={8}
                  isAnimationActive={false}
                />
              )}
              <Area
                yAxisId="price"
                type="monotone"
                dataKey="close"
                stroke={strokeColor}
                strokeWidth={2}
                fillOpacity={1}
                fill={`url(#priceGrad-${gradientId})`}
                activeDot={{ r: 4, strokeWidth: 2, stroke: '#111827', fill: strokeColor }}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
