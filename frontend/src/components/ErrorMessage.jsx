import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { clsx } from 'clsx';

export default function ErrorMessage({
  title = 'Failed to load data',
  error,
  message,
  onRetry,
  compact = false,
  className = '',
}) {
  const errorText =
    message ||
    (typeof error === 'string' ? error : error?.message) ||
    'Unable to reach the NiftyAI backend server at http://localhost:8000. Please verify the API is running and try again.';

  if (compact) {
    return (
      <div
        className={clsx(
          'flex items-center justify-between gap-3 px-4 py-3 rounded-lg bg-red-500/10 border border-red-500/25 text-red-300 text-sm',
          className
        )}
        role="alert"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />
          <span className="truncate">{errorText}</span>
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-red-500/20 hover:bg-red-500/30 text-red-200 text-xs font-medium transition-colors shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Retry
          </button>
        )}
      </div>
    );
  }

  return (
    <div
      className={clsx(
        'rounded-xl bg-gray-900 border border-red-500/30 p-6 text-center max-w-lg mx-auto my-6 shadow-terminal',
        className
      )}
      role="alert"
    >
      <div className="w-12 h-12 rounded-full bg-red-500/10 border border-red-500/20 flex items-center justify-center mx-auto mb-4">
        <AlertTriangle className="w-6 h-6 text-red-400" />
      </div>
      <h3 className="text-base font-semibold text-gray-100 mb-1.5">{title}</h3>
      <p className="text-sm text-gray-400 mb-5 leading-relaxed">{errorText}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium transition-colors"
        >
          <RefreshCw className="w-4 h-4" />
          Try Again
        </button>
      )}
    </div>
  );
}
