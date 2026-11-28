import React from 'react';
import { NavLink } from 'react-router-dom';
import {
  Activity,
  Bot,
  ChevronLeft,
  ChevronRight,
  LayoutDashboard,
  LineChart,
  Target,
  TrendingUp,
  X,
} from 'lucide-react';
import { clsx } from 'clsx';

const NAV_ITEMS = [
  {
    to: '/',
    label: 'Dashboard',
    icon: LayoutDashboard,
    end: true,
  },
  {
    to: '/stocks',
    label: 'Stocks',
    icon: TrendingUp,
  },
  {
    to: '/forecast',
    label: 'Forecast',
    icon: LineChart,
  },
  {
    to: '/recommendations',
    label: 'Recommendations',
    icon: Target,
  },
  {
    to: '/agent',
    label: 'AI Agent',
    icon: Bot,
    isAI: true,
  },
];

export default function Sidebar({
  collapsed = false,
  onToggleCollapse,
  mobileOpen = false,
  onCloseMobile,
}) {
  const sidebarContent = (isMobile = false) => {
    const isCompact = !isMobile && collapsed;

    return (
      <div className="flex flex-col h-full bg-gray-900 border-r border-gray-800 select-none">
        {/* Brand Header */}
        <div
          className={clsx(
            'h-16 flex items-center border-b border-gray-800 px-4 shrink-0',
            isCompact ? 'justify-center' : 'justify-between'
          )}
        >
          <NavLink
            to="/"
            onClick={isMobile ? onCloseMobile : undefined}
            className="flex items-center gap-3 min-w-0"
          >
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-blue-500 to-purple-600 flex items-center justify-center shadow-glowPurple shrink-0">
              <Activity className="w-5 h-5 text-white" />
            </div>
            {!isCompact && (
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="text-lg font-bold tracking-tight text-white">
                    Nifty<span className="text-blue-400">AI</span>
                  </span>
                </div>
                <p className="text-[10px] uppercase tracking-widest text-gray-400 font-medium">
                  Market Terminal
                </p>
              </div>
            )}
          </NavLink>

          {isMobile ? (
            <button
              type="button"
              onClick={onCloseMobile}
              className="p-1.5 rounded-lg text-gray-400 hover:text-gray-200 hover:bg-gray-800 transition-colors"
              aria-label="Close navigation menu"
            >
              <X className="w-5 h-5" />
            </button>
          ) : null}
        </div>

        {/* Navigation Links */}
        <nav className="flex-1 px-3 py-5 space-y-1.5 overflow-y-auto">
          {!isCompact && (
            <div className="px-3 mb-2 text-[11px] font-semibold uppercase tracking-wider text-gray-500">
              Navigation
            </div>
          )}

          {NAV_ITEMS.map(({ to, label, icon: Icon, end, isAI }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={isMobile ? onCloseMobile : undefined}
              title={isCompact ? label : undefined}
              className={({ isActive }) =>
                clsx(
                  'group flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-all duration-150 relative',
                  isCompact && 'justify-center px-2',
                  isActive
                    ? isAI
                      ? 'bg-purple-500/15 text-purple-300 border border-purple-500/30'
                      : 'bg-blue-500/15 text-blue-400 border border-blue-500/30'
                    : 'text-gray-400 hover:text-gray-100 hover:bg-gray-800/80 border border-transparent'
                )
              }
            >
              {({ isActive }) => (
                <>
                  <Icon
                    className={clsx(
                      'w-5 h-5 shrink-0 transition-colors',
                      isActive
                        ? isAI
                          ? 'text-purple-400'
                          : 'text-blue-400'
                        : isAI
                        ? 'text-purple-400/80 group-hover:text-purple-300'
                        : 'text-gray-400 group-hover:text-gray-200'
                    )}
                  />
                  {!isCompact && (
                    <span className="truncate flex-1">{label}</span>
                  )}
                  {!isCompact && isAI && (
                    <span className="px-1.5 py-0.5 text-[10px] font-semibold rounded bg-purple-500/20 text-purple-300 border border-purple-500/30">
                      LIVE
                    </span>
                  )}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        {/* Footer / Collapse Control */}
        <div className="p-3 border-t border-gray-800 space-y-2 shrink-0">
          {!isCompact && (
            <div className="px-3 py-2.5 rounded-xl bg-gray-950/70 border border-gray-800/80">
              <div className="flex items-center justify-between text-xs">
                <span className="text-gray-400 font-medium">NSE Index</span>
                <span className="inline-flex items-center gap-1.5 text-emerald-400 font-medium">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                  NIFTY 50
                </span>
              </div>
              <p className="text-[11px] text-gray-500 mt-1">
                AI Forecasting & Technicals
              </p>
            </div>
          )}

          {!isMobile && onToggleCollapse && (
            <button
              type="button"
              onClick={onToggleCollapse}
              className={clsx(
                'w-full flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-medium text-gray-400 hover:text-gray-200 hover:bg-gray-800 transition-colors',
                isCompact ? 'justify-center' : 'justify-between'
              )}
              aria-label={isCompact ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {!isCompact && <span>Collapse sidebar</span>}
              {isCompact ? (
                <ChevronRight className="w-4 h-4" />
              ) : (
                <ChevronLeft className="w-4 h-4" />
              )}
            </button>
          )}
        </div>
      </div>
    );
  };

  return (
    <>
      {/* Desktop Sidebar */}
      <aside
        className={clsx(
          'hidden lg:block shrink-0 transition-all duration-200 h-screen sticky top-0 z-30',
          collapsed ? 'w-20' : 'w-64'
        )}
      >
        {sidebarContent(false)}
      </aside>

      {/* Mobile Drawer Overlay */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-sm"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative w-64 max-w-[80vw] h-full z-10 shadow-2xl">
            {sidebarContent(true)}
          </aside>
        </div>
      )}
    </>
  );
}
