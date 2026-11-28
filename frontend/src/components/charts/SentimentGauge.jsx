import React from 'react';
import { clsx } from 'clsx';
import { toFiniteNumber } from '../../utils/formatters';

const ZONES = [
  {
    key: 'very_bearish',
    label: 'Very Bearish',
    shortLabel: 'V. Bearish',
    min: -1.0,
    max: -0.6,
    startDeg: 179,
    endDeg: 145,
    color: '#DC2626',
    textColor: 'text-red-400',
    badgeClasses: 'bg-red-500/15 text-red-400 border-red-500/30',
  },
  {
    key: 'bearish',
    label: 'Bearish',
    shortLabel: 'Bearish',
    min: -0.6,
    max: -0.2,
    startDeg: 143,
    endDeg: 109,
    color: '#F97316',
    textColor: 'text-orange-400',
    badgeClasses: 'bg-orange-500/15 text-orange-400 border-orange-500/30',
  },
  {
    key: 'neutral',
    label: 'Neutral',
    shortLabel: 'Neutral',
    min: -0.2,
    max: 0.2,
    startDeg: 107,
    endDeg: 73,
    color: '#F59E0B',
    textColor: 'text-amber-400',
    badgeClasses: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  },
  {
    key: 'bullish',
    label: 'Bullish',
    shortLabel: 'Bullish',
    min: 0.2,
    max: 0.6,
    startDeg: 71,
    endDeg: 37,
    color: '#22C55E',
    textColor: 'text-green-400',
    badgeClasses: 'bg-green-500/15 text-green-400 border-green-500/30',
  },
  {
    key: 'very_bullish',
    label: 'Very Bullish',
    shortLabel: 'V. Bullish',
    min: 0.6,
    max: 1.01,
    startDeg: 35,
    endDeg: 1,
    color: '#10B981',
    textColor: 'text-emerald-400',
    badgeClasses: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  },
];

function polarToCartesian(cx, cy, radius, angleDeg) {
  const rad = (angleDeg * Math.PI) / 180;
  return {
    x: cx + radius * Math.cos(rad),
    y: cy - radius * Math.sin(rad),
  };
}

function describeArc(cx, cy, radius, startDeg, endDeg) {
  const start = polarToCartesian(cx, cy, radius, startDeg);
  const end = polarToCartesian(cx, cy, radius, endDeg);
  const largeArcFlag = Math.abs(startDeg - endDeg) > 180 ? 1 : 0;
  return `M ${start.x.toFixed(2)} ${start.y.toFixed(2)} A ${radius} ${radius} 0 ${largeArcFlag} 1 ${end.x.toFixed(2)} ${end.y.toFixed(2)}`;
}

export function getSentimentZone(score) {
  const clamped = Math.max(-1, Math.min(1, score));
  return (
    ZONES.find((z) => clamped >= z.min && clamped < z.max) ||
    ZONES[ZONES.length - 1]
  );
}

export default function SentimentGauge({
  score = 0,
  label,
  title = 'Sentiment Score',
  subtitle,
  compact = false,
  className = '',
}) {
  const numericScore = toFiniteNumber(score) ?? 0;
  const clampedScore = Math.max(-1, Math.min(1, numericScore));
  const zone = getSentimentZone(clampedScore);

  const cx = 160;
  const cy = 148;
  const radius = 104;
  const strokeWidth = 20;

  // Map [-1, +1] -> [180deg, 0deg]
  const needleAngle = 90 - clampedScore * 90;
  const needleTip = polarToCartesian(cx, cy, radius - 16, needleAngle);
  const baseLeft = polarToCartesian(cx, cy, 6, needleAngle + 90);
  const baseRight = polarToCartesian(cx, cy, 6, needleAngle - 90);

  return (
    <div
      className={clsx(
        'rounded-xl bg-gray-900 border border-gray-800 p-4 sm:p-5 flex flex-col items-center',
        className
      )}
    >
      <div className="w-full flex items-center justify-between gap-2 mb-2">
        <div>
          <h3 className="text-sm sm:text-base font-semibold text-gray-100">
            {title}
          </h3>
          {subtitle && (
            <p className="text-xs text-gray-400 mt-0.5">{subtitle}</p>
          )}
        </div>
        <span
          className={clsx(
            'px-2.5 py-1 rounded-full text-xs font-semibold border',
            zone.badgeClasses
          )}
        >
          {label || zone.label}
        </span>
      </div>

      <div className={clsx('w-full flex justify-center', compact ? 'max-w-[260px]' : 'max-w-[330px]')}>
        <svg
          viewBox="0 0 320 190"
          className="w-full h-auto overflow-visible"
          role="img"
          aria-label={`Sentiment gauge reading ${clampedScore.toFixed(2)} (${zone.label})`}
        >
          {/* Subtle inner background track */}
          <path
            d={describeArc(cx, cy, radius, 180, 0)}
            fill="none"
            stroke="#1F2937"
            strokeWidth={strokeWidth + 4}
            strokeLinecap="round"
            opacity={0.45}
          />

          {/* 5 Sentiment Arc Segments */}
          {ZONES.map((z) => {
            const isActive = z.key === zone.key;
            return (
              <path
                key={z.key}
                d={describeArc(cx, cy, radius, z.startDeg, z.endDeg)}
                fill="none"
                stroke={z.color}
                strokeWidth={isActive ? strokeWidth + 3 : strokeWidth}
                strokeLinecap="butt"
                opacity={isActive ? 1 : 0.45}
              />
            );
          })}

          {/* Scale endpoints & midpoint */}
          <text
            x="38"
            y="168"
            textAnchor="middle"
            className="fill-gray-500 text-[11px] font-mono"
          >
            -1.0
          </text>
          <text
            x="160"
            y="24"
            textAnchor="middle"
            className="fill-gray-500 text-[11px] font-mono"
          >
            0.0
          </text>
          <text
            x="282"
            y="168"
            textAnchor="middle"
            className="fill-gray-500 text-[11px] font-mono"
          >
            +1.0
          </text>

          {/* Tapered Needle */}
          <polygon
            points={`${baseLeft.x.toFixed(2)},${baseLeft.y.toFixed(2)} ${needleTip.x.toFixed(2)},${needleTip.y.toFixed(2)} ${baseRight.x.toFixed(2)},${baseRight.y.toFixed(2)}`}
            fill="#F3F4F6"
          />
          <circle cx={cx} cy={cy} r="9" fill="#1F2937" stroke="#F3F4F6" strokeWidth="2.5" />

          {/* Score Readout */}
          <text
            x={cx}
            y={cy + 34}
            textAnchor="middle"
            className="fill-gray-100 text-xl font-bold font-mono"
          >
            {clampedScore > 0 ? `+${clampedScore.toFixed(2)}` : clampedScore.toFixed(2)}
          </text>
        </svg>
      </div>

      {/* 5 Zone Labels */}
      <div className="w-full grid grid-cols-5 gap-1 mt-1 text-center">
        {ZONES.map((z) => {
          const isActive = z.key === zone.key;
          return (
            <div
              key={z.key}
              className={clsx(
                'px-1 py-1 rounded text-[10px] sm:text-[11px] font-medium transition-colors',
                isActive
                  ? clsx('bg-gray-800 font-semibold', z.textColor)
                  : 'text-gray-500'
              )}
              title={z.label}
            >
              {compact ? z.shortLabel : z.label}
            </div>
          );
        })}
      </div>
    </div>
  );
}
