import React, { useMemo } from 'react';
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { clsx } from 'clsx';
import {
  formatCurrency,
  formatDate,
  parseDateSafe,
  toFiniteNumber,
} from '../../utils/formatters';

function ForecastTooltip({ active, payload }) {
  if (!active || !payload || payload.length === 0) return null;
  const row = payload[0]?.payload;
  if (!row) return null;

  return (
    <div className="rounded-xl bg-gray-900/95 backdrop-blur-md border border-gray-700 px-3.5 py-2.5 shadow-terminal text-xs space-y-1.5 min-w-[205px]">
      <div className="font-semibold text-gray-200 border-b border-gray-800 pb-1 flex items-center justify-between gap-3">
        <span>{formatDate(row.rawDate)}</span>
        {row.isToday && (
          <span className="px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 text-[10px]">
            Today
          </span>
        )}
      </div>

      {row.historicalPrice !== null && row.historicalPrice !== undefined && (
        <div className="flex items-center justify-between gap-4">
          <span className="text-blue-400">Historical</span>
          <span className="font-mono font-semibold text-gray-100">
            {formatCurrency(row.historicalPrice)}
          </span>
        </div>
      )}

      {row.forecastPrice !== null && row.forecastPrice !== undefined && !row.isAnchorOnly && (
        <>
          <div className="flex items-center justify-between gap-4">
            <span className="text-purple-400">Predicted</span>
            <span className="font-mono font-semibold text-purple-300">
              {formatCurrency(row.forecastPrice)}
            </span>
          </div>
          {Array.isArray(row.band80) && (
            <div className="flex items-center justify-between gap-4 text-gray-300">
              <span className="text-gray-400">80% Band</span>
              <span className="font-mono text-[11px]">
                {formatCurrency(row.band80[0])} – {formatCurrency(row.band80[1])}
              </span>
            </div>
          )}
          {Array.isArray(row.band95) && (
            <div className="flex items-center justify-between gap-4 text-gray-400">
              <span>95% Band</span>
              <span className="font-mono text-[11px]">
                {formatCurrency(row.band95[0])} – {formatCurrency(row.band95[1])}
              </span>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function ForecastChart({
  historical = [],
  forecast = [],
  symbol = '',
  todayDate,
  height = 400,
  className = '',
}) {
  const { chartData, todayLabel, yDomain } = useMemo(() => {
    const map = new Map();

    const parsedHist = (Array.isArray(historical) ? historical : [])
      .map((item) => {
        const rawDate = item.date || item.timestamp || item.ds;
        const parsed = parseDateSafe(rawDate);
        const price =
          toFiniteNumber(item.close) ??
          toFiniteNumber(item.price) ??
          toFiniteNumber(item.y) ??
          toFiniteNumber(item.value);
        if (!rawDate || price === null) return null;
        return {
          key: parsed ? formatDate(parsed, 'yyyy-MM-dd') : String(rawDate),
          rawDate,
          ts: parsed ? parsed.getTime() : 0,
          label: parsed ? formatDate(parsed, 'dd MMM') : String(rawDate),
          historicalPrice: price,
        };
      })
      .filter(Boolean)
      .sort((a, b) => a.ts - b.ts);

    // Keep recent 90 points of history for crisp visual balance with forecast horizon
    const recentHist = parsedHist.slice(-90);

    for (const pt of recentHist) {
      map.set(pt.key, {
        ...pt,
        forecastPrice: null,
        band80: null,
        band95: null,
        isToday: false,
      });
    }

    const lastHistPoint = recentHist[recentHist.length - 1];
    let anchorKey = lastHistPoint?.key || null;

    if (todayDate) {
      const parsedToday = parseDateSafe(todayDate);
      if (parsedToday) {
        const tKey = formatDate(parsedToday, 'yyyy-MM-dd');
        if (map.has(tKey)) {
          anchorKey = tKey;
        }
      }
    }

    if (anchorKey && map.has(anchorKey)) {
      const anchor = map.get(anchorKey);
      anchor.isToday = true;
      anchor.isAnchorOnly = true;
      anchor.forecastPrice = anchor.historicalPrice;
      anchor.band80 = [anchor.historicalPrice, anchor.historicalPrice];
      anchor.band95 = [anchor.historicalPrice, anchor.historicalPrice];
    }

    const parsedForecast = (Array.isArray(forecast) ? forecast : [])
      .map((item) => {
        const rawDate = item.date || item.timestamp || item.ds;
        const parsed = parseDateSafe(rawDate);
        const predicted =
          toFiniteNumber(item.predicted_close) ??
          toFiniteNumber(item.predicted) ??
          toFiniteNumber(item.forecast) ??
          toFiniteNumber(item.yhat) ??
          toFiniteNumber(item.mean) ??
          toFiniteNumber(item.price) ??
          toFiniteNumber(item.close);

        if (!rawDate || predicted === null) return null;

        const lower80 =
          toFiniteNumber(item.lower_bound_80) ??
          toFiniteNumber(item.lower_80) ??
          toFiniteNumber(item.ci_80_lower) ??
          toFiniteNumber(item.p10) ??
          toFiniteNumber(item.yhat_lower_80) ??
          predicted * 0.96;

        const upper80 =
          toFiniteNumber(item.upper_bound_80) ??
          toFiniteNumber(item.upper_80) ??
          toFiniteNumber(item.ci_80_upper) ??
          toFiniteNumber(item.p90) ??
          toFiniteNumber(item.yhat_upper_80) ??
          predicted * 1.04;

        const lower95 =
          toFiniteNumber(item.lower_bound_95) ??
          toFiniteNumber(item.lower_95) ??
          toFiniteNumber(item.ci_95_lower) ??
          toFiniteNumber(item.yhat_lower) ??
          toFiniteNumber(item.p025) ??
          Math.min(lower80, predicted * 0.92);

        const upper95 =
          toFiniteNumber(item.upper_bound_95) ??
          toFiniteNumber(item.upper_95) ??
          toFiniteNumber(item.ci_95_upper) ??
          toFiniteNumber(item.yhat_upper) ??
          toFiniteNumber(item.p975) ??
          Math.max(upper80, predicted * 1.08);

        return {
          key: parsed ? formatDate(parsed, 'yyyy-MM-dd') : String(rawDate),
          rawDate,
          ts: parsed ? parsed.getTime() : 0,
          label: parsed ? formatDate(parsed, 'dd MMM') : String(rawDate),
          forecastPrice: predicted,
          band80: [Math.min(lower80, upper80), Math.max(lower80, upper80)],
          band95: [Math.min(lower95, upper95), Math.max(lower95, upper95)],
        };
      })
      .filter(Boolean)
      .sort((a, b) => a.ts - b.ts);

    for (const fpt of parsedForecast) {
      const existing = map.get(fpt.key);
      if (existing) {
        existing.forecastPrice = fpt.forecastPrice;
        existing.band80 = fpt.band80;
        existing.band95 = fpt.band95;
        existing.isAnchorOnly = false;
      } else {
        map.set(fpt.key, {
          ...fpt,
          historicalPrice: null,
          isToday: false,
        });
      }
    }

    const merged = Array.from(map.values()).sort((a, b) => a.ts - b.ts);

    let minVal = Infinity;
    let maxVal = -Infinity;
    for (const pt of merged) {
      if (pt.historicalPrice !== null) {
        minVal = Math.min(minVal, pt.historicalPrice);
        maxVal = Math.max(maxVal, pt.historicalPrice);
      }
      if (pt.forecastPrice !== null) {
        minVal = Math.min(minVal, pt.forecastPrice);
        maxVal = Math.max(maxVal, pt.forecastPrice);
      }
      if (Array.isArray(pt.band95)) {
        minVal = Math.min(minVal, pt.band95[0]);
        maxVal = Math.max(maxVal, pt.band95[1]);
      }
      if (Array.isArray(pt.band80)) {
        minVal = Math.min(minVal, pt.band80[0]);
        maxVal = Math.max(maxVal, pt.band80[1]);
      }
    }

    const span = maxVal - minVal || maxVal * 0.05 || 10;
    const computedDomain =
      Number.isFinite(minVal) && Number.isFinite(maxVal)
        ? [Math.max(0, minVal - span * 0.08), maxVal + span * 0.08]
        : ['auto', 'auto'];

    const todayRow = merged.find((r) => r.isToday);

    return {
      chartData: merged,
      todayLabel: todayRow ? todayRow.label : null,
      yDomain: computedDomain,
    };
  }, [forecast, historical, todayDate]);

  return (
    <div
      className={clsx(
        'rounded-xl bg-gray-900 border border-gray-800 p-4 sm:p-5',
        className
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div>
          <h3 className="text-sm sm:text-base font-semibold text-gray-100">
            {symbol ? `${symbol} Price Forecast & Confidence Bands` : 'AI Price Forecast'}
          </h3>
          <p className="text-xs text-gray-400 mt-0.5">
            Historical trajectory with projected mean and 80% / 95% confidence intervals
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-0.5 bg-blue-500 inline-block" />
            Historical
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-0.5 border-t-2 border-dashed border-purple-400 inline-block" />
            Forecast
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-2.5 rounded-sm bg-purple-500/40 inline-block" />
            80% CI
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-2.5 rounded-sm bg-purple-500/20 inline-block" />
            95% CI
          </span>
        </div>
      </div>

      {chartData.length === 0 ? (
        <div
          className="flex items-center justify-center text-sm text-gray-500 border border-dashed border-gray-800 rounded-lg"
          style={{ height }}
        >
          No forecast data available.
        </div>
      ) : (
        <div style={{ width: '100%', height }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={chartData}
              margin={{ top: 14, right: 12, left: 0, bottom: 0 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="#1F2937" vertical={false} />
              <XAxis
                dataKey="label"
                stroke="#6B7280"
                tick={{ fill: '#9CA3AF', fontSize: 11 }}
                tickLine={false}
                axisLine={{ stroke: '#1F2937' }}
                minTickGap={26}
              />
              <YAxis
                orientation="right"
                domain={yDomain}
                stroke="#6B7280"
                tick={{ fill: '#9CA3AF', fontSize: 11 }}
                tickLine={false}
                axisLine={false}
                width={74}
                tickFormatter={(val) => `₹${Math.round(val).toLocaleString('en-IN')}`}
              />
              <Tooltip content={<ForecastTooltip />} />
              <Legend
                verticalAlign="bottom"
                height={28}
                wrapperStyle={{ fontSize: '12px', color: '#9CA3AF' }}
              />

              {todayLabel && (
                <ReferenceLine
                  x={todayLabel}
                  stroke="#8B5CF6"
                  strokeDasharray="4 4"
                  strokeWidth={1.5}
                  label={{
                    value: 'Today',
                    position: 'top',
                    fill: '#C4B5FD',
                    fontSize: 11,
                  }}
                />
              )}

              {/* 95% Confidence Band (Lighter shade) */}
              <Area
                type="monotone"
                dataKey="band95"
                name="95% Confidence"
                stroke="none"
                fill="#8B5CF6"
                fillOpacity={0.14}
                connectNulls={false}
                isAnimationActive={false}
              />

              {/* 80% Confidence Band (Darker shade) */}
              <Area
                type="monotone"
                dataKey="band80"
                name="80% Confidence"
                stroke="none"
                fill="#8B5CF6"
                fillOpacity={0.3}
                connectNulls={false}
                isAnimationActive={false}
              />

              {/* Historical Prices Solid Line */}
              <Line
                type="monotone"
                dataKey="historicalPrice"
                name="Historical Price"
                stroke="#3B82F6"
                strokeWidth={2.25}
                dot={false}
                activeDot={{ r: 4, fill: '#3B82F6', stroke: '#111827', strokeWidth: 2 }}
                connectNulls={false}
                isAnimationActive={false}
              />

              {/* Forecast Predicted Dashed Line */}
              <Line
                type="monotone"
                dataKey="forecastPrice"
                name="Forecast Price"
                stroke="#A78BFA"
                strokeWidth={2.25}
                strokeDasharray="6 4"
                dot={false}
                activeDot={{ r: 4, fill: '#A78BFA', stroke: '#111827', strokeWidth: 2 }}
                connectNulls={false}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
