import React, { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Brain,
  Calendar,
  Cpu,
  LineChart,
  RefreshCw,
  TrendingUp,
} from 'lucide-react';
import { clsx } from 'clsx';
import {
  getStock,
  getStockForecast,
  getStockPrices,
  getStocks,
  refreshStockForecast,
} from '../api/client';
import LoadingSpinner from '../components/LoadingSpinner';
import ErrorMessage from '../components/ErrorMessage';
import ForecastChart from '../components/charts/ForecastChart';
import {
  formatCurrency,
  formatDate,
  formatDateTime,
  formatNumber,
  formatPercent,
  getChangeColor,
  toFiniteNumber,
} from '../utils/formatters';

export default function ForecastView() {
  const { symbol: routeSymbol } = useParams();
  const queryClient = useQueryClient();
  const [selectedSymbol, setSelectedSymbol] = useState(
    routeSymbol ? decodeURIComponent(routeSymbol).toUpperCase() : ''
  );
  const [horizonWeeks, setHorizonWeeks] = useState(12);

  const stocksQuery = useQuery({
    queryKey: ['stocks'],
    queryFn: () => getStocks(),
  });

  const stockOptions = useMemo(() => {
    const raw = Array.isArray(stocksQuery.data)
      ? stocksQuery.data
      : stocksQuery.data?.stocks || stocksQuery.data?.items || stocksQuery.data?.data || [];
    return raw.map((item) => ({
      symbol: item.symbol || item.ticker,
      name: item.name || item.company_name || item.company || '',
    }));
  }, [stocksQuery.data]);

  useEffect(() => {
    if (!selectedSymbol && stockOptions.length > 0) {
      setSelectedSymbol(stockOptions[0].symbol);
    }
  }, [selectedSymbol, stockOptions]);

  const activeSymbol = selectedSymbol || 'RELIANCE';

  const stockQuery = useQuery({
    queryKey: ['stock', activeSymbol],
    queryFn: () => getStock(activeSymbol),
    enabled: Boolean(activeSymbol),
  });

  const embeddedPrices = useMemo(() => {
    const s = stockQuery.data;
    if (!s) return null;
    const arr = s.prices || s.history || s.historical_prices || s.ohlcv;
    return Array.isArray(arr) && arr.length > 0 ? arr : null;
  }, [stockQuery.data]);

  const pricesQuery = useQuery({
    queryKey: ['stockPrices', activeSymbol],
    queryFn: () => getStockPrices(activeSymbol),
    enabled: Boolean(activeSymbol) && stockQuery.isSuccess && !embeddedPrices,
  });

  const forecastQuery = useQuery({
    queryKey: ['stockForecast', activeSymbol, horizonWeeks],
    queryFn: () => getStockForecast(activeSymbol, { weeks: horizonWeeks, horizon: horizonWeeks }),
    enabled: Boolean(activeSymbol),
  });

  const regenerateMutation = useMutation({
    mutationFn: () =>
      refreshStockForecast(activeSymbol, { weeks: horizonWeeks, horizon: horizonWeeks }),
    onSuccess: (newData) => {
      queryClient.setQueryData(['stockForecast', activeSymbol, horizonWeeks], newData);
      queryClient.invalidateQueries({ queryKey: ['stockForecast', activeSymbol] });
    },
  });

  const forecastParsed = useMemo(() => {
    const raw = forecastQuery.data || {};
    const list = Array.isArray(raw)
      ? raw
      : raw.forecast_points || raw.forecast || raw.predictions || raw.series || raw.data || [];

    const historicalFromForecast = Array.isArray(raw.historical) ? raw.historical : null;
    const priceFallback = Array.isArray(pricesQuery.data)
      ? pricesQuery.data
      : pricesQuery.data?.prices || pricesQuery.data?.history || [];
    const historical = historicalFromForecast || embeddedPrices || priceFallback;

    const modelInfo = raw.model_info || raw.model || raw.metadata || {};
    const metrics = modelInfo.metrics || raw.metrics || {};

    const currentPrice =
      toFiniteNumber(stockQuery.data?.current_price) ??
      toFiniteNumber(stockQuery.data?.price) ??
      toFiniteNumber(raw.current_price);

    return {
      list,
      historical,
      currentPrice,
      modelName:
        modelInfo.model_type ||
        modelInfo.name ||
        modelInfo.model_name ||
        raw.model_name ||
        'BigQuery ML TimesFM (AI.FORECAST)',
      horizon: modelInfo.horizon || raw.horizon || `${horizonWeeks} Weeks`,
      trainedAt: modelInfo.trained_at || raw.generated_at || raw.updated_at,
      rmse: toFiniteNumber(metrics.rmse ?? raw.rmse),
      mae: toFiniteNumber(metrics.mae ?? raw.mae),
      mape: toFiniteNumber(metrics.mape ?? raw.mape),
      r2: toFiniteNumber(metrics.r2 ?? raw.r2),
      trainingPoints: modelInfo.training_samples || raw.training_points,
    };
  }, [forecastQuery.data, pricesQuery.data, embeddedPrices, stockQuery.data, horizonWeeks]);

  const finalPoint = forecastParsed.list[forecastParsed.list.length - 1];
  const terminalPredicted = finalPoint
    ? toFiniteNumber(
        finalPoint.predicted_close ??
          finalPoint.predicted ??
          finalPoint.forecast ??
          finalPoint.yhat ??
          finalPoint.price
      )
    : null;
  const impliedChangePct =
    terminalPredicted !== null &&
    forecastParsed.currentPrice !== null &&
    forecastParsed.currentPrice > 0
      ? ((terminalPredicted - forecastParsed.currentPrice) /
          forecastParsed.currentPrice) *
        100
      : null;

  return (
    <div className="space-y-6">
      {/* Header & Selector Bar */}
      <section className="rounded-2xl bg-gray-900 border border-gray-800 p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4 shadow-terminal">
        <div>
          <div className="flex items-center gap-2">
            <LineChart className="w-5 h-5 text-purple-400" />
            <h2 className="text-xl font-bold text-gray-100">
              AI Price Forecast Studio
            </h2>
          </div>
          <p className="text-sm text-gray-400 mt-0.5">
            Probabilistic multi-week trajectory with 80% and 95% confidence bands
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Stock Selector Dropdown */}
          <select
            value={activeSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="px-3.5 py-2 rounded-xl bg-gray-950 border border-gray-800 text-sm text-gray-100 font-medium focus:outline-none focus:border-blue-500 min-w-[220px]"
            aria-label="Select stock symbol"
          >
            {stockOptions.length > 0 ? (
              stockOptions.map((opt) => (
                <option key={opt.symbol} value={opt.symbol}>
                  {opt.symbol} {opt.name ? `— ${opt.name}` : ''}
                </option>
              ))
            ) : (
              <option value={activeSymbol}>{activeSymbol}</option>
            )}
          </select>

          {/* Horizon Selector */}
          <div className="inline-flex rounded-xl bg-gray-950 border border-gray-800 p-1">
            {[4, 8, 12, 24].map((wk) => (
              <button
                key={wk}
                type="button"
                onClick={() => setHorizonWeeks(wk)}
                className={clsx(
                  'px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors',
                  horizonWeeks === wk
                    ? 'bg-purple-600 text-white'
                    : 'text-gray-400 hover:text-gray-200'
                )}
              >
                {wk}W
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => regenerateMutation.mutate()}
            disabled={regenerateMutation.isPending || forecastQuery.isFetching}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-60 text-white text-sm font-medium transition-colors"
          >
            <RefreshCw
              className={clsx(
                'w-4 h-4',
                (regenerateMutation.isPending || forecastQuery.isFetching) &&
                  'animate-spin'
              )}
            />
            Regenerate
          </button>
        </div>
      </section>

      {forecastQuery.isLoading ? (
        <LoadingSpinner fullPage label={`Generating forecast for ${activeSymbol}...`} />
      ) : forecastQuery.isError ? (
        <ErrorMessage
          title={`Unable to load forecast for ${activeSymbol}`}
          error={forecastQuery.error}
          onRetry={() => forecastQuery.refetch()}
        />
      ) : (
        <>
          {/* Large ForecastChart */}
          <ForecastChart
            historical={forecastParsed.historical}
            forecast={forecastParsed.list}
            symbol={activeSymbol}
            height={460}
          />

          {/* Model Info Panel + Summary Cards */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div className="lg:col-span-1 rounded-xl bg-gray-900 border border-gray-800 p-5 space-y-4">
              <div className="flex items-center justify-between border-b border-gray-800 pb-3">
                <div className="flex items-center gap-2">
                  <Cpu className="w-5 h-5 text-purple-400" />
                  <h3 className="text-base font-semibold text-gray-100">
                    Model Info
                  </h3>
                </div>
                <Link
                  to={`/stocks/${encodeURIComponent(activeSymbol)}`}
                  className="text-xs text-blue-400 hover:text-blue-300 font-medium"
                >
                  Stock details →
                </Link>
              </div>

              <div className="space-y-3 text-sm">
                <div className="flex items-center justify-between">
                  <span className="text-gray-400 flex items-center gap-1.5">
                    <Brain className="w-4 h-4 text-purple-400" />
                    Model
                  </span>
                  <span className="font-medium text-gray-100">
                    {forecastParsed.modelName}
                  </span>
                </div>

                <div className="flex items-center justify-between">
                  <span className="text-gray-400 flex items-center gap-1.5">
                    <Calendar className="w-4 h-4 text-blue-400" />
                    Horizon
                  </span>
                  <span className="font-mono text-gray-200">
                    {forecastParsed.horizon}
                  </span>
                </div>

                <div className="flex items-center justify-between">
                  <span className="text-gray-400 flex items-center gap-1.5">
                    <TrendingUp className="w-4 h-4 text-emerald-400" />
                    Target End Price
                  </span>
                  <div className="text-right">
                    <span className="font-mono font-semibold text-purple-300">
                      {formatCurrency(terminalPredicted)}
                    </span>
                    {impliedChangePct !== null && (
                      <span
                        className={clsx(
                          'block text-xs font-mono',
                          getChangeColor(impliedChangePct)
                        )}
                      >
                        {formatPercent(impliedChangePct)}
                      </span>
                    )}
                  </div>
                </div>

                {forecastParsed.trainedAt && (
                  <div className="flex items-center justify-between">
                    <span className="text-gray-400">Generated</span>
                    <span className="text-xs text-gray-300">
                      {formatDateTime(forecastParsed.trainedAt)}
                    </span>
                  </div>
                )}
              </div>

              {/* Validation Metrics */}
              <div className="grid grid-cols-2 gap-2.5 pt-2 border-t border-gray-800">
                <div className="rounded-lg bg-gray-950 border border-gray-800 p-3">
                  <div className="text-[11px] text-gray-500">RMSE</div>
                  <div className="text-sm font-mono font-semibold text-gray-200 mt-0.5">
                    {formatNumber(forecastParsed.rmse, 2)}
                  </div>
                </div>
                <div className="rounded-lg bg-gray-950 border border-gray-800 p-3">
                  <div className="text-[11px] text-gray-500">MAE</div>
                  <div className="text-sm font-mono font-semibold text-gray-200 mt-0.5">
                    {formatNumber(forecastParsed.mae, 2)}
                  </div>
                </div>
                <div className="rounded-lg bg-gray-950 border border-gray-800 p-3">
                  <div className="text-[11px] text-gray-500">MAPE</div>
                  <div className="text-sm font-mono font-semibold text-gray-200 mt-0.5">
                    {forecastParsed.mape !== null
                      ? `${formatNumber(forecastParsed.mape, 2)}%`
                      : '—'}
                  </div>
                </div>
                <div className="rounded-lg bg-gray-950 border border-gray-800 p-3">
                  <div className="text-[11px] text-gray-500">Training Samples</div>
                  <div className="text-sm font-mono font-semibold text-gray-200 mt-0.5">
                    {forecastParsed.trainingPoints ?? forecastParsed.historical.length ?? '—'}
                  </div>
                </div>
              </div>
            </div>

            {/* Forecast Data Table */}
            <div className="lg:col-span-2 rounded-xl bg-gray-900 border border-gray-800 overflow-hidden">
              <div className="px-5 py-4 border-b border-gray-800 flex items-center justify-between">
                <div>
                  <h3 className="text-base font-semibold text-gray-100">
                    Forecast Values ({activeSymbol})
                  </h3>
                  <p className="text-xs text-gray-400 mt-0.5">
                    Predicted prices with 80% and 95% confidence ranges
                  </p>
                </div>
                {forecastParsed.currentPrice !== null && (
                  <span className="text-xs font-mono text-gray-400">
                    Spot:{' '}
                    <span className="text-gray-100 font-semibold">
                      {formatCurrency(forecastParsed.currentPrice)}
                    </span>
                  </span>
                )}
              </div>

              {forecastParsed.list.length === 0 ? (
                <div className="p-10 text-center text-sm text-gray-500">
                  No forecast data points returned for {activeSymbol}.
                </div>
              ) : (
                <div className="overflow-x-auto max-h-[420px]">
                  <table className="w-full text-sm text-left">
                    <thead className="bg-gray-950/80 text-xs uppercase text-gray-400 border-b border-gray-800 sticky top-0">
                      <tr>
                        <th className="px-5 py-3 font-medium">Date</th>
                        <th className="px-5 py-3 font-medium text-right">Predicted</th>
                        <th className="px-5 py-3 font-medium text-right">80% Range</th>
                        <th className="px-5 py-3 font-medium text-right">95% Range</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-800/80">
                      {forecastParsed.list.map((pt, idx) => {
                        const predicted = toFiniteNumber(
                          pt.predicted_close ??
                            pt.predicted ??
                            pt.forecast ??
                            pt.yhat ??
                            pt.mean ??
                            pt.price
                        );
                        const l80 = toFiniteNumber(pt.lower_bound_80 ?? pt.lower_80 ?? pt.ci_80_lower ?? pt.p10);
                        const u80 = toFiniteNumber(pt.upper_bound_80 ?? pt.upper_80 ?? pt.ci_80_upper ?? pt.p90);
                        const l95 = toFiniteNumber(pt.lower_bound_95 ?? pt.lower_95 ?? pt.ci_95_lower ?? pt.yhat_lower);
                        const u95 = toFiniteNumber(pt.upper_bound_95 ?? pt.upper_95 ?? pt.ci_95_upper ?? pt.yhat_upper);

                        return (
                          <tr key={pt.date || idx} className="hover:bg-gray-800/50 transition-colors">
                            <td className="px-5 py-3 font-medium text-gray-200 whitespace-nowrap">
                              {formatDate(pt.date || pt.ds)}
                            </td>
                            <td className="px-5 py-3 text-right font-mono font-semibold text-purple-300 whitespace-nowrap">
                              {formatCurrency(predicted)}
                            </td>
                            <td className="px-5 py-3 text-right font-mono text-gray-300 whitespace-nowrap">
                              {l80 !== null && u80 !== null
                                ? `${formatCurrency(l80)} – ${formatCurrency(u80)}`
                                : '—'}
                            </td>
                            <td className="px-5 py-3 text-right font-mono text-gray-400 whitespace-nowrap">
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
          </div>
        </>
      )}
    </div>
  );
}
