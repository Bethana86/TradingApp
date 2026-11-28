import React from 'react';
import { clsx } from 'clsx';
import { ArrowUpRight, ArrowDownRight, Minus } from 'lucide-react';

const ACTION_CONFIG = {
  BUY: {
    label: 'BUY',
    classes: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    dot: 'bg-emerald-400',
    Icon: ArrowUpRight,
  },
  STRONG_BUY: {
    label: 'STRONG BUY',
    classes: 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40',
    dot: 'bg-emerald-300',
    Icon: ArrowUpRight,
  },
  SELL: {
    label: 'SELL',
    classes: 'bg-red-500/15 text-red-400 border-red-500/30',
    dot: 'bg-red-400',
    Icon: ArrowDownRight,
  },
  STRONG_SELL: {
    label: 'STRONG SELL',
    classes: 'bg-red-500/20 text-red-300 border-red-400/40',
    dot: 'bg-red-300',
    Icon: ArrowDownRight,
  },
  HOLD: {
    label: 'HOLD',
    classes: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    dot: 'bg-amber-400',
    Icon: Minus,
  },
};

const SIZE_CLASSES = {
  sm: 'px-2 py-0.5 text-[11px] gap-1',
  md: 'px-2.5 py-1 text-xs gap-1.5',
  lg: 'px-3.5 py-1.5 text-sm gap-2',
};

export function normalizeAction(action) {
  if (!action) return 'HOLD';
  const normalized = String(action).trim().toUpperCase().replace(/\s+/g, '_');
  if (normalized.includes('STRONG') && normalized.includes('BUY')) return 'STRONG_BUY';
  if (normalized.includes('STRONG') && normalized.includes('SELL')) return 'STRONG_SELL';
  if (normalized.includes('BUY') || normalized.includes('ACCUMULATE')) return 'BUY';
  if (normalized.includes('SELL') || normalized.includes('REDUCE')) return 'SELL';
  return 'HOLD';
}

export default function RecommendationBadge({
  action,
  confidence,
  size = 'md',
  showIcon = true,
  className = '',
}) {
  const key = normalizeAction(action);
  const config = ACTION_CONFIG[key] || ACTION_CONFIG.HOLD;
  const { Icon } = config;

  const parsedConfidence =
    confidence !== undefined && confidence !== null && Number.isFinite(Number(confidence))
      ? Number(confidence) <= 1
        ? Math.round(Number(confidence) * 100)
        : Math.round(Number(confidence))
      : null;

  return (
    <span
      className={clsx(
        'inline-flex items-center font-semibold tracking-wide rounded-full border whitespace-nowrap transition-colors',
        config.classes,
        SIZE_CLASSES[size] || SIZE_CLASSES.md,
        className
      )}
    >
      {showIcon && (
        <Icon
          className={clsx(
            size === 'sm' ? 'w-3 h-3' : size === 'lg' ? 'w-4 h-4' : 'w-3.5 h-3.5'
          )}
        />
      )}
      <span>{config.label}</span>
      {parsedConfidence !== null && (
        <span className="opacity-80 font-mono text-[0.9em]">
          · {parsedConfidence}%
        </span>
      )}
    </span>
  );
}
