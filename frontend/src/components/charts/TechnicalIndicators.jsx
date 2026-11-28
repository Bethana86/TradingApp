import React, { useMemo } from 'react';
import { Activity, ArrowDownRight, ArrowUpRight, Gauge, Minus } from 'lucide-react';
import { clsx } from 'clsx';
import {
  formatCurrency,
  formatNumber,
  formatPercent,
  toFiniteNumber,
} from '../../utils/formatters';

function classifySignal(signalText) {
  if (!signalText) return 'neutral';
  const s = String(signalText).toLowerCase();
  if (s.includes('buy') || s.includes('bull') || s.includes('oversold')) return 'bullish';
  if (s.includes('sell') || s.includes('bear') || s.includes('overbought')) return 'bearish';
  return 'neutral';
}

function SignalPill({ type, label }) {
  const kind = classifySignal(type || label);
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border',
        kind === 'bullish' && 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
        kind === 'bearish' && 'bg-red-500/15 text-red-400 border-red-500/30',
        kind === 'neutral' && 'bg-amber-500/15 text-amber-400 border-amber-500/30'
      )}
    >
      {kind === 'bullish' && <ArrowUpRight className="w-3 h-3" />}
      {kind === 'bearish' && <ArrowDownRight className="w-3 h-3" />}
      {kind === 'neutral' && <Minus className="w-3 h-3" />}
      {label || (kind === 'bullish' ? 'Bullish' : kind === 'bearish' ? 'Bearish' : 'Neutral')}
    </span>
  );
}

export default function TechnicalIndicators({
  analysis,
  currentPrice,
  className = '',
}) {
  const parsed = useMemo(() => {
    const data = analysis || {};
    const indicators = data.indicators || data;
    const techList = Array.isArray(data.technical_indicators)
      ? data.technical_indicators
      : [];

    const price =
      toFiniteNumber(currentPrice) ??
      toFiniteNumber(data.current_price) ??
      toFiniteNumber(data.price) ??
      toFiniteNumber(data.close);

    const findTechItem = (matcher) =>
      techList.find((item) => matcher(String(item?.name || '').toLowerCase()));

    // RSI
    const rsiItem = findTechItem((n) => n.includes('rsi'));
    const rsiObj = typeof indicators.rsi === 'object' ? indicators.rsi : null;
    const rsiValue =
      toFiniteNumber(rsiItem?.value) ??
      toFiniteNumber(rsiObj?.value) ??
      toFiniteNumber(rsiObj?.rsi_14) ??
      toFiniteNumber(indicators.rsi_14) ??
      toFiniteNumber(indicators.rsi);

    let rsiZone = 'Neutral';
    if (rsiValue !== null) {
      if (rsiValue >= 70) rsiZone = 'Overbought';
      else if (rsiValue <= 30) rsiZone = 'Oversold';
    }

    // MACD
    const macdItem = findTechItem(
      (n) => n.includes('macd') && !n.includes('signal') && !n.includes('hist')
    );
    const macdSigItem = findTechItem((n) => n.includes('macd') && n.includes('signal'));
    const macdHistItem = findTechItem((n) => n.includes('macd') && n.includes('hist'));
    const macdObj = typeof indicators.macd === 'object' ? indicators.macd : {};
    const macdLine =
      toFiniteNumber(macdItem?.value) ??
      toFiniteNumber(macdObj?.macd_line) ??
      toFiniteNumber(macdObj?.macd) ??
      toFiniteNumber(macdObj?.value) ??
      toFiniteNumber(macdObj?.line) ??
      toFiniteNumber(indicators.macd_line);
    const macdSignal =
      toFiniteNumber(macdSigItem?.value) ??
      toFiniteNumber(macdObj?.signal_line) ??
      toFiniteNumber(macdObj?.signal) ??
      toFiniteNumber(indicators.macd_signal);
    const macdHist =
      toFiniteNumber(macdHistItem?.value) ??
      toFiniteNumber(macdObj?.histogram) ??
      toFiniteNumber(macdObj?.hist) ??
      toFiniteNumber(indicators.macd_histogram) ??
      (macdLine !== null && macdSignal !== null ? macdLine - macdSignal : null);

    const macdTrend =
      macdItem?.signal ||
      macdObj?.trend ||
      macdObj?.crossover ||
      (macdLine !== null && macdSignal !== null
        ? macdLine >= macdSignal
          ? 'Bullish'
          : 'Bearish'
        : macdLine !== null
        ? macdLine >= 0
          ? 'Bullish'
          : 'Bearish'
        : 'Neutral');

    // Moving Averages & Price Levels
    const maSource =
      indicators.moving_averages || data.moving_averages || indicators.mas || {};
    const maEntries = [];

    const addMA = (label, rawVal, explicitSignal) => {
      const val =
        typeof rawVal === 'object' && rawVal !== null
          ? toFiniteNumber(rawVal.value ?? rawVal.price)
          : toFiniteNumber(rawVal);
      if (val === null) return;
      const sig =
        explicitSignal ||
        (typeof rawVal === 'object' ? rawVal?.signal : null) ||
        (price !== null ? (price >= val ? 'Bullish' : 'Bearish') : 'Neutral');
      const diffPct = price !== null && val > 0 ? ((price - val) / val) * 100 : null;
      maEntries.push({ label, value: val, signal: sig, diffPct });
    };

    if (Array.isArray(maSource)) {
      maSource.forEach((item) => {
        addMA(
          item.name || item.label || item.period || 'MA',
          item.value ?? item.price,
          item.signal
        );
      });
    } else if (typeof maSource === 'object' && maSource !== null) {
      Object.entries(maSource).forEach(([key, val]) => {
        const prettyName = key.toUpperCase().replace(/_/g, ' ');
        addMA(prettyName, val);
      });
    }

    if (maEntries.length === 0 && techList.length > 0) {
      techList.forEach((item) => {
        const n = String(item?.name || '').toLowerCase();
        if (
          n.includes('sma') ||
          n.includes('ema') ||
          n.includes('vwap') ||
          n.includes('bollinger')
        ) {
          addMA(item.name, item.value, item.signal);
        }
      });
    }

    // Also pull top-level SMA/EMA fields if moving_averages wasn't populated
    if (maEntries.length === 0) {
      const flatKeys = [
        ['SMA 20', indicators.sma_20 ?? indicators.sma20],
        ['SMA 50', indicators.sma_50 ?? indicators.sma50],
        ['SMA 200', indicators.sma_200 ?? indicators.sma200],
        ['EMA 12', indicators.ema_12 ?? indicators.ema12],
        ['EMA 20', indicators.ema_20 ?? indicators.ema20],
        ['EMA 26', indicators.ema_26 ?? indicators.ema26],
        ['EMA 50', indicators.ema_50 ?? indicators.ema50],
      ];
      flatKeys.forEach(([label, val]) => addMA(label, val));
    }

    // Signal summary counts
    const summaryObj = data.summary && typeof data.summary === 'object'
      ? data.summary
      : data.signal_summary || indicators.summary || {};
    let bullishCount = toFiniteNumber(
      summaryObj.bullish ?? summaryObj.bullish_count ?? data.bullish_signals
    );
    let bearishCount = toFiniteNumber(
      summaryObj.bearish ?? summaryObj.bearish_count ?? data.bearish_signals
    );
    let neutralCount = toFiniteNumber(
      summaryObj.neutral ?? summaryObj.neutral_count ?? data.neutral_signals
    );

    if (bullishCount === null && bearishCount === null) {
      let b = 0;
      let s = 0;
      let n = 0;

      if (techList.length > 0) {
        techList.forEach((item) => {
          const kind = classifySignal(item.signal);
          if (kind === 'bullish') b += 1;
          else if (kind === 'bearish') s += 1;
          else n += 1;
        });
      } else {
        if (rsiValue !== null) {
          if (rsiValue <= 30) b += 1;
          else if (rsiValue >= 70) s += 1;
          else n += 1;
        }
        if (macdLine !== null && macdSignal !== null) {
          if (macdLine > macdSignal) b += 1;
          else if (macdLine < macdSignal) s += 1;
          else n += 1;
        }
        maEntries.forEach((ma) => {
          const kind = classifySignal(ma.signal);
          if (kind === 'bullish') b += 1;
          else if (kind === 'bearish') s += 1;
          else n += 1;
        });
      }

      bullishCount = b;
      bearishCount = s;
      neutralCount = n;
    }

    neutralCount = neutralCount ?? 0;
    bullishCount = bullishCount ?? 0;
    bearishCount = bearishCount ?? 0;

    const totalSignals = Math.max(1, bullishCount + bearishCount + neutralCount);
    const overallSignal =
      summaryObj.overall ||
      data.overall_signal ||
      data.trend ||
      data.signal ||
      (bullishCount > bearishCount
        ? 'Bullish'
        : bearishCount > bullishCount
        ? 'Bearish'
        : 'Neutral');

    // Bollinger Bands (optional extra panel if present)
    const bb = indicators.bollinger_bands || indicators.bollinger || {};
    const bbUpper = toFiniteNumber(bb.upper ?? indicators.bb_upper);
    const bbMiddle = toFiniteNumber(bb.middle ?? indicators.bb_middle);
    const bbLower = toFiniteNumber(bb.lower ?? indicators.bb_lower);

    const supportLevels = Array.isArray(data.support_levels) ? data.support_levels : [];
    const resistanceLevels = Array.isArray(data.resistance_levels) ? data.resistance_levels : [];
    const summaryText = typeof data.summary === 'string' ? data.summary : null;

    return {
      price,
      rsiValue,
      rsiZone,
      macdLine,
      macdSignal,
      macdHist,
      macdTrend,
      maEntries,
      techList,
      supportLevels,
      resistanceLevels,
      summaryText,
      bullishCount,
      bearishCount,
      neutralCount,
      totalSignals,
      overallSignal,
      bbUpper,
      bbMiddle,
      bbLower,
    };
  }, [analysis, currentPrice]);

  const rsiPct =
    parsed.rsiValue !== null ? Math.max(0, Math.min(100, parsed.rsiValue)) : null;

  return (
    <div className={clsx('space-y-5', className)}>
      {/* Signal Summary Card */}
      <div className="rounded-xl bg-gray-900 border border-gray-800 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-2.5">
            <Activity className="w-5 h-5 text-blue-400" />
            <div>
              <h3 className="text-base font-semibold text-gray-100">
                Technical Signal Summary
              </h3>
              <p className="text-xs text-gray-400">
                Aggregated oscillator and moving average consensus
              </p>
            </div>
          </div>
          <SignalPill type={parsed.overallSignal} label={parsed.overallSignal} />
        </div>

        <div className="grid grid-cols-3 gap-3 mb-4">
          <div className="rounded-lg bg-emerald-500/10 border border-emerald-500/20 p-3 text-center">
            <div className="text-2xl font-bold font-mono text-emerald-400">
              {parsed.bullishCount}
            </div>
            <div className="text-xs text-emerald-300/80 mt-0.5">Bullish</div>
          </div>
          <div className="rounded-lg bg-amber-500/10 border border-amber-500/20 p-3 text-center">
            <div className="text-2xl font-bold font-mono text-amber-400">
              {parsed.neutralCount}
            </div>
            <div className="text-xs text-amber-300/80 mt-0.5">Neutral</div>
          </div>
          <div className="rounded-lg bg-red-500/10 border border-red-500/20 p-3 text-center">
            <div className="text-2xl font-bold font-mono text-red-400">
              {parsed.bearishCount}
            </div>
            <div className="text-xs text-red-300/80 mt-0.5">Bearish</div>
          </div>
        </div>

        {/* Proportion Bar */}
        <div className="h-2.5 w-full rounded-full bg-gray-800 overflow-hidden flex">
          <div
            className="bg-emerald-500 transition-all duration-300"
            style={{ width: `${(parsed.bullishCount / parsed.totalSignals) * 100}%` }}
          />
          <div
            className="bg-amber-500 transition-all duration-300"
            style={{ width: `${(parsed.neutralCount / parsed.totalSignals) * 100}%` }}
          />
          <div
            className="bg-red-500 transition-all duration-300"
            style={{ width: `${(parsed.bearishCount / parsed.totalSignals) * 100}%` }}
          />
        </div>

        {parsed.summaryText && (
          <p className="text-xs text-gray-300 mt-3 pt-3 border-t border-gray-800 leading-relaxed">
            {parsed.summaryText}
          </p>
        )}
      </div>

      {(parsed.supportLevels.length > 0 || parsed.resistanceLevels.length > 0) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="rounded-xl bg-gray-900 border border-gray-800 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-emerald-400 mb-2">
              Support Levels
            </div>
            <div className="flex flex-wrap gap-2">
              {parsed.supportLevels.map((lvl, idx) => (
                <span
                  key={idx}
                  className="px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs font-mono text-emerald-300"
                >
                  {formatCurrency(lvl)}
                </span>
              ))}
            </div>
          </div>
          <div className="rounded-xl bg-gray-900 border border-gray-800 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-red-400 mb-2">
              Resistance Levels
            </div>
            <div className="flex flex-wrap gap-2">
              {parsed.resistanceLevels.map((lvl, idx) => (
                <span
                  key={idx}
                  className="px-2.5 py-1 rounded-lg bg-red-500/10 border border-red-500/20 text-xs font-mono text-red-300"
                >
                  {formatCurrency(lvl)}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* RSI & MACD Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* RSI Gauge */}
        <div className="rounded-xl bg-gray-900 border border-gray-800 p-5 flex flex-col justify-between">
          <div className="flex items-start justify-between gap-2 mb-4">
            <div className="flex items-center gap-2">
              <Gauge className="w-5 h-5 text-blue-400" />
              <div>
                <h4 className="text-sm font-semibold text-gray-100">
                  RSI (14) Momentum
                </h4>
                <p className="text-xs text-gray-400">
                  Oversold (&lt;30) · Neutral (30–70) · Overbought (&gt;70)
                </p>
              </div>
            </div>
            <SignalPill type={parsed.rsiZone} label={parsed.rsiZone} />
          </div>

          {rsiPct !== null ? (
            <div className="space-y-4 my-2">
              <div className="flex items-baseline justify-between">
                <span className="text-3xl font-bold font-mono text-gray-100">
                  {rsiPct.toFixed(2)}
                </span>
                <span className="text-xs text-gray-400">Scale 0 – 100</span>
              </div>

              <div className="relative pt-2 pb-1">
                <div className="h-3.5 w-full rounded-full overflow-hidden flex border border-gray-800">
                  <div className="w-[30%] bg-emerald-500/35 border-r border-gray-900" />
                  <div className="w-[40%] bg-blue-500/25 border-r border-gray-900" />
                  <div className="w-[30%] bg-red-500/35" />
                </div>

                {/* Needle Marker */}
                <div
                  className="absolute top-0.5 -translate-x-1/2 flex flex-col items-center transition-all duration-300"
                  style={{ left: `${rsiPct}%` }}
                >
                  <div className="w-3.5 h-5 rounded-sm bg-white border-2 border-gray-950 shadow" />
                </div>
              </div>

              <div className="flex justify-between text-[11px] font-mono text-gray-500">
                <span>0</span>
                <span className="text-emerald-400">30 Oversold</span>
                <span>50</span>
                <span className="text-red-400">70 Overbought</span>
                <span>100</span>
              </div>
            </div>
          ) : (
            <div className="py-8 text-center text-sm text-gray-500">
              RSI data not available
            </div>
          )}
        </div>

        {/* MACD Display */}
        <div className="rounded-xl bg-gray-900 border border-gray-800 p-5 flex flex-col justify-between">
          <div className="flex items-start justify-between gap-2 mb-4">
            <div>
              <h4 className="text-sm font-semibold text-gray-100">
                MACD (12, 26, 9)
              </h4>
              <p className="text-xs text-gray-400">
                Trend-following momentum indicator
              </p>
            </div>
            <SignalPill type={parsed.macdTrend} label={parsed.macdTrend} />
          </div>

          {parsed.macdLine !== null || parsed.macdSignal !== null ? (
            <div className="space-y-4">
              <div className="grid grid-cols-3 gap-3">
                <div className="rounded-lg bg-gray-950 border border-gray-800 p-3">
                  <div className="text-[11px] text-gray-400">MACD Line</div>
                  <div className="text-base font-bold font-mono text-blue-400 mt-1">
                    {formatNumber(parsed.macdLine, 2)}
                  </div>
                </div>
                <div className="rounded-lg bg-gray-950 border border-gray-800 p-3">
                  <div className="text-[11px] text-gray-400">Signal Line</div>
                  <div className="text-base font-bold font-mono text-amber-400 mt-1">
                    {formatNumber(parsed.macdSignal, 2)}
                  </div>
                </div>
                <div className="rounded-lg bg-gray-950 border border-gray-800 p-3">
                  <div className="text-[11px] text-gray-400">Histogram</div>
                  <div
                    className={clsx(
                      'text-base font-bold font-mono mt-1',
                      (parsed.macdHist ?? 0) >= 0 ? 'text-green-400' : 'text-red-400'
                    )}
                  >
                    {parsed.macdHist !== null && parsed.macdHist > 0 ? '+' : ''}
                    {formatNumber(parsed.macdHist, 2)}
                  </div>
                </div>
              </div>

              {(parsed.bbUpper !== null || parsed.bbLower !== null) && (
                <div className="rounded-lg bg-gray-950/70 border border-gray-800 px-3 py-2.5 flex items-center justify-between text-xs">
                  <span className="text-gray-400">Bollinger Bands</span>
                  <span className="font-mono text-gray-300">
                    {formatCurrency(parsed.bbLower)} · {formatCurrency(parsed.bbMiddle)} ·{' '}
                    {formatCurrency(parsed.bbUpper)}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <div className="py-8 text-center text-sm text-gray-500">
              MACD data not available
            </div>
          )}
        </div>
      </div>

      {/* Moving Averages Table */}
      <div className="rounded-xl bg-gray-900 border border-gray-800 overflow-hidden">
        <div className="px-5 py-4 border-b border-gray-800 flex items-center justify-between">
          <div>
            <h4 className="text-sm sm:text-base font-semibold text-gray-100">
              Moving Averages
            </h4>
            <p className="text-xs text-gray-400 mt-0.5">
              Simple & exponential moving averages relative to current price
            </p>
          </div>
          {parsed.price !== null && (
            <span className="text-xs font-mono text-gray-400">
              Spot: <span className="text-gray-100 font-semibold">{formatCurrency(parsed.price)}</span>
            </span>
          )}
        </div>

        {parsed.maEntries.length === 0 ? (
          <div className="p-8 text-center text-sm text-gray-500">
            No moving average levels available.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-gray-950/70 text-xs uppercase text-gray-400 border-b border-gray-800">
                <tr>
                  <th className="px-5 py-3 font-medium">Indicator</th>
                  <th className="px-5 py-3 font-medium text-right">Value (₹)</th>
                  <th className="px-5 py-3 font-medium text-right">Price Diff</th>
                  <th className="px-5 py-3 font-medium text-right">Signal</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800/80">
                {parsed.maEntries.map((ma) => (
                  <tr
                    key={ma.label}
                    className="hover:bg-gray-800/50 transition-colors"
                  >
                    <td className="px-5 py-3 font-medium text-gray-200">
                      {ma.label}
                    </td>
                    <td className="px-5 py-3 text-right font-mono text-gray-100">
                      {formatCurrency(ma.value)}
                    </td>
                    <td
                      className={clsx(
                        'px-5 py-3 text-right font-mono',
                        ma.diffPct === null
                          ? 'text-gray-500'
                          : ma.diffPct >= 0
                          ? 'text-green-400'
                          : 'text-red-400'
                      )}
                    >
                      {ma.diffPct !== null ? formatPercent(ma.diffPct) : '—'}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <SignalPill type={ma.signal} label={ma.signal} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
