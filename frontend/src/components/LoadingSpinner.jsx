import React from 'react';
import { clsx } from 'clsx';

const SIZE_MAP = {
  sm: 'w-5 h-5 border-2',
  md: 'w-8 h-8 border-2',
  lg: 'w-12 h-12 border-[3px]',
};

export default function LoadingSpinner({
  size = 'md',
  label = 'Loading market data...',
  fullPage = false,
  className = '',
}) {
  const spinner = (
    <div
      className={clsx(
        'flex flex-col items-center justify-center gap-3 text-gray-400',
        fullPage ? 'min-h-[60vh]' : 'py-10',
        className
      )}
      role="status"
      aria-live="polite"
    >
      <div className="relative flex items-center justify-center">
        <div
          className={clsx(
            'rounded-full border-gray-800 border-t-blue-500 border-r-purple-500 animate-spin',
            SIZE_MAP[size] || SIZE_MAP.md
          )}
        />
      </div>
      {label && (
        <p className="text-sm font-medium text-gray-400 animate-pulse">{label}</p>
      )}
    </div>
  );

  return spinner;
}
