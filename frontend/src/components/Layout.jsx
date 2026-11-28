import React, { useState } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { Bot, Menu, Search } from 'lucide-react';
import Sidebar from './Sidebar';

const ROUTE_TITLES = [
  { match: (p) => p === '/', title: 'Market Dashboard' },
  { match: (p) => p === '/stocks', title: 'Nifty 50 Stocks' },
  { match: (p) => p.startsWith('/stocks/'), title: 'Stock Analysis' },
  { match: (p) => p.startsWith('/forecast'), title: 'AI Price Forecast' },
  { match: (p) => p === '/recommendations', title: 'AI Recommendations' },
  { match: (p) => p === '/agent', title: 'NiftyAI Agent' },
];

export default function Layout({ children }) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [quickSearch, setQuickSearch] = useState('');
  const location = useLocation();
  const navigate = useNavigate();

  const currentRoute = ROUTE_TITLES.find((r) => r.match(location.pathname));
  const pageTitle = currentRoute ? currentRoute.title : 'NiftyAI';

  const handleQuickSearch = (e) => {
    e.preventDefault();
    const cleaned = quickSearch.trim().toUpperCase();
    if (!cleaned) return;
    setQuickSearch('');
    navigate(`/stocks/${encodeURIComponent(cleaned)}`);
  };

  return (
    <div className="min-h-screen bg-gray-950 text-gray-100 flex">
      <Sidebar
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((prev) => !prev)}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Header */}
        <header className="h-16 sticky top-0 z-20 bg-gray-900/85 backdrop-blur-md border-b border-gray-800 px-4 sm:px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-2 rounded-lg text-gray-400 hover:text-gray-100 hover:bg-gray-800 transition-colors"
              aria-label="Open navigation menu"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="min-w-0">
              <h1 className="text-base sm:text-lg font-semibold text-gray-100 truncate">
                {pageTitle}
              </h1>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* Quick Symbol Jump */}
            <form
              onSubmit={handleQuickSearch}
              className="hidden sm:flex items-center relative"
            >
              <Search className="w-4 h-4 text-gray-500 absolute left-3 pointer-events-none" />
              <input
                type="text"
                value={quickSearch}
                onChange={(e) => setQuickSearch(e.target.value)}
                placeholder="Jump to symbol (e.g. RELIANCE)"
                className="w-56 md:w-64 pl-9 pr-3 py-1.5 text-sm rounded-lg bg-gray-950 border border-gray-800 text-gray-200 placeholder-gray-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/40 transition-colors"
              />
            </form>

            <Link
              to="/agent"
              className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-purple-500/15 hover:bg-purple-500/25 text-purple-300 border border-purple-500/30 text-xs sm:text-sm font-medium transition-colors"
            >
              <Bot className="w-4 h-4 text-purple-400" />
              <span className="hidden md:inline">Ask NiftyAI</span>
            </Link>
          </div>
        </header>

        {/* Main Workspace */}
        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1600px] w-full mx-auto">
          {children || <Outlet />}
        </main>
      </div>
    </div>
  );
}
