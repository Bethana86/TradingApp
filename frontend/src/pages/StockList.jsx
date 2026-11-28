import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  LayoutGrid,
  List,
  Search,
  X,
} from 'lucide-react';
import { clsx } from 'clsx';
import { getStocks } from '../api/client';
import LoadingSpinner from '../components/LoadingSpinner';
import ErrorMessage from '../components/ErrorMessage';
import RecommendationBadge from '../components/RecommendationBadge';
import StockCard from '../components/StockCard';
import {
  formatCurrency,
  formatPercent,
  formatVolume,
  getChangeColor,
  toFiniteNumber,
} from '../utils/formatters';

function normalizeStock(raw) {
  return {
    symbol: raw.symbol || raw.ticker || '',
    name: raw.name || raw.company_name || raw.company || '',
    sector: raw.sector || raw.industry || '',
    price:
      toFiniteNumber(raw.current_price) ??
      toFiniteNumber(raw.price) ??
      toFiniteNumber(raw.last_price) ??
      toFiniteNumber(raw.close),
    changePercent:
      toFiniteNumber(raw.change_percent) ??
      toFiniteNumber(raw.change_pct) ??
      toFiniteNumber(raw.pct_change) ??
      toFiniteNumber(raw.percent_change),
    volume: toFiniteNumber(raw.volume),
    recommendation:
      raw.recommendation?.action ||
      (typeof raw.recommendation === 'string' ? raw.recommendation : null) ||
      raw.action ||
      null,
    sparkline: raw.sparkline || raw.mini_chart || raw.recent_prices || raw.prices,
  };
}

export default function StockList() {
  const navigate = useNavigate();
  const [searchQuery, setSearchQuery] = useState('');
  const [sortField, setSortField] = useState('symbol');
  const [sortDir, setSortDir] = useState('asc');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [viewMode, setViewMode] = useState('table');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['stocks'],
    queryFn: () => getStocks(),
  });

  const stocks = useMemo(() => {
    const list = Array.isArray(data)
      ? data
      : data?.stocks || data?.items || data?.data || [];
    return list.map(normalizeStock);
  }, [data]);

  const filteredAndSorted = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const filtered = q
      ? stocks.filter(
          (s) =>
            s.symbol.toLowerCase().includes(q) ||
            s.name.toLowerCase().includes(q) ||
            s.sector.toLowerCase().includes(q)
        )
      : stocks;

    const sorted = [...filtered].sort((a, b) => {
      const dir = sortDir === 'asc' ? 1 : -1;
      if (sortField === 'symbol' || sortField === 'name' || sortField === 'recommendation') {
        return String(a[sortField] || '').localeCompare(String(b[sortField] || '')) * dir;
      }
      const valA = a[sortField] ?? -Infinity;
      const valB = b[sortField] ?? -Infinity;
      return (valA - valB) * dir;
    });

    return sorted;
  }, [stocks, searchQuery, sortField, sortDir]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSorted.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const paginated = useMemo(() => {
    const start = (safePage - 1) * pageSize;
    return filteredAndSorted.slice(start, start + pageSize);
  }, [filteredAndSorted, safePage, pageSize]);

  const handleSort = (field) => {
    if (sortField === field) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDir(field === 'symbol' || field === 'name' ? 'asc' : 'desc');
    }
    setPage(1);
  };

  const handleSearchChange = (e) => {
    setSearchQuery(e.target.value);
    setPage(1);
  };

  const renderSortIcon = (field) => {
    if (sortField !== field) {
      return <ArrowUpDown className="w-3.5 h-3.5 text-gray-600 inline ml-1" />;
    }
    return sortDir === 'asc' ? (
      <ArrowUp className="w-3.5 h-3.5 text-blue-400 inline ml-1" />
    ) : (
      <ArrowDown className="w-3.5 h-3.5 text-blue-400 inline ml-1" />
    );
  };

  if (isLoading) {
    return <LoadingSpinner fullPage label="Loading Nifty 50 stocks..." />;
  }

  if (isError) {
    return (
      <ErrorMessage
        title="Unable to load stocks list"
        error={error}
        onRetry={refetch}
      />
    );
  }

  const startIdx = filteredAndSorted.length === 0 ? 0 : (safePage - 1) * pageSize + 1;
  const endIdx = Math.min(safePage * pageSize, filteredAndSorted.length);

  return (
    <div className="space-y-5">
      {/* Header & Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-gray-100">
            Nifty 50 Constituents
          </h2>
          <p className="text-sm text-gray-400 mt-0.5">
            Click any stock to open price charts, technicals, AI forecast & sentiment
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="relative flex-1 sm:w-72">
            <Search className="w-4 h-4 text-gray-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={searchQuery}
              onChange={handleSearchChange}
              placeholder="Search symbol or company..."
              className="w-full pl-9 pr-8 py-2 rounded-xl bg-gray-900 border border-gray-800 text-sm text-gray-100 placeholder-gray-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/40 transition-colors"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  setPage(1);
                }}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300"
                aria-label="Clear search"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          <div className="inline-flex rounded-xl bg-gray-900 border border-gray-800 p-1">
            <button
              type="button"
              onClick={() => setViewMode('table')}
              className={clsx(
                'p-1.5 rounded-lg transition-colors',
                viewMode === 'table'
                  ? 'bg-blue-600 text-white'
                  : 'text-gray-400 hover:text-gray-200'
              )}
              title="Table view"
              aria-label="Table view"
            >
              <List className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode('grid')}
              className={clsx(
                'p-1.5 rounded-lg transition-colors',
                viewMode === 'grid'
                  ? 'bg-blue-600 text-white'
                  : 'text-gray-400 hover:text-gray-200'
              )}
              title="Card grid view"
              aria-label="Card grid view"
            >
              <LayoutGrid className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Table / Grid Container */}
      <div className="rounded-xl bg-gray-900 border border-gray-800 overflow-hidden shadow-terminal">
        {viewMode === 'grid' ? (
          <div className="p-4 sm:p-5">
            {paginated.length === 0 ? (
              <div className="py-12 text-center text-gray-500 text-sm">
                No stocks match "{searchQuery}".
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
                {paginated.map((stock) => (
                  <StockCard
                    key={stock.symbol}
                    stock={{
                      ...stock,
                      current_price: stock.price,
                      change_percent: stock.changePercent,
                    }}
                  />
                ))}
              </div>
            )}
          </div>
        ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-gray-950/80 border-b border-gray-800 text-xs uppercase tracking-wider text-gray-400">
              <tr>
                <th
                  onClick={() => handleSort('symbol')}
                  className="px-5 py-3.5 font-semibold cursor-pointer hover:text-gray-200 select-none whitespace-nowrap"
                >
                  Symbol {renderSortIcon('symbol')}
                </th>
                <th
                  onClick={() => handleSort('name')}
                  className="px-5 py-3.5 font-semibold cursor-pointer hover:text-gray-200 select-none"
                >
                  Company {renderSortIcon('name')}
                </th>
                <th
                  onClick={() => handleSort('price')}
                  className="px-5 py-3.5 font-semibold cursor-pointer hover:text-gray-200 select-none text-right whitespace-nowrap"
                >
                  Price (₹) {renderSortIcon('price')}
                </th>
                <th
                  onClick={() => handleSort('changePercent')}
                  className="px-5 py-3.5 font-semibold cursor-pointer hover:text-gray-200 select-none text-right whitespace-nowrap"
                >
                  Change (%) {renderSortIcon('changePercent')}
                </th>
                <th
                  onClick={() => handleSort('volume')}
                  className="px-5 py-3.5 font-semibold cursor-pointer hover:text-gray-200 select-none text-right whitespace-nowrap"
                >
                  Volume {renderSortIcon('volume')}
                </th>
                <th
                  onClick={() => handleSort('recommendation')}
                  className="px-5 py-3.5 font-semibold cursor-pointer hover:text-gray-200 select-none text-right whitespace-nowrap"
                >
                  Recommendation {renderSortIcon('recommendation')}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/80">
              {paginated.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-12 text-center text-gray-500">
                    No stocks match "{searchQuery}".
                  </td>
                </tr>
              ) : (
                paginated.map((stock) => (
                  <tr
                    key={stock.symbol}
                    onClick={() =>
                      navigate(`/stocks/${encodeURIComponent(stock.symbol)}`)
                    }
                    className="hover:bg-gray-800/70 transition-colors cursor-pointer group"
                  >
                    <td className="px-5 py-3.5 font-bold text-gray-100 group-hover:text-blue-400 transition-colors whitespace-nowrap">
                      {stock.symbol}
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="text-gray-200 font-medium truncate max-w-[260px]">
                        {stock.name || '—'}
                      </div>
                      {stock.sector && (
                        <div className="text-[11px] text-gray-500">{stock.sector}</div>
                      )}
                    </td>
                    <td className="px-5 py-3.5 text-right font-mono font-semibold text-gray-100 whitespace-nowrap">
                      {formatCurrency(stock.price)}
                    </td>
                    <td
                      className={clsx(
                        'px-5 py-3.5 text-right font-mono font-semibold whitespace-nowrap',
                        getChangeColor(stock.changePercent)
                      )}
                    >
                      {formatPercent(stock.changePercent)}
                    </td>
                    <td className="px-5 py-3.5 text-right font-mono text-gray-300 whitespace-nowrap">
                      {formatVolume(stock.volume)}
                    </td>
                    <td className="px-5 py-3.5 text-right whitespace-nowrap">
                      {stock.recommendation ? (
                        <RecommendationBadge
                          action={stock.recommendation}
                          size="sm"
                        />
                      ) : (
                        <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-blue-500/10 text-blue-400 border border-blue-500/20">
                          Analyze →
                        </span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        )}

        {/* Pagination Bar */}
        <div className="px-5 py-3.5 bg-gray-950/60 border-t border-gray-800 flex flex-wrap items-center justify-between gap-3 text-xs text-gray-400">
          <div className="flex items-center gap-3">
            <span>
              Showing <span className="text-gray-200 font-medium">{startIdx}–{endIdx}</span>{' '}
              of <span className="text-gray-200 font-medium">{filteredAndSorted.length}</span>{' '}
              stocks
            </span>
            <select
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPage(1);
              }}
              className="rounded-lg bg-gray-900 border border-gray-800 px-2 py-1 text-gray-300 focus:outline-none focus:border-blue-500"
              aria-label="Rows per page"
            >
              <option value={15}>15 / page</option>
              <option value={20}>20 / page</option>
              <option value={25}>25 / page</option>
              <option value={50}>50 / page</option>
            </select>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="p-1.5 rounded-lg bg-gray-900 border border-gray-800 hover:bg-gray-800 disabled:opacity-40 disabled:pointer-events-none text-gray-300 transition-colors"
              aria-label="Previous page"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="px-2.5 font-mono text-gray-300">
              Page {safePage} / {totalPages}
            </span>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="p-1.5 rounded-lg bg-gray-900 border border-gray-800 hover:bg-gray-800 disabled:opacity-40 disabled:pointer-events-none text-gray-300 transition-colors"
              aria-label="Next page"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
