import { format, isValid, parseISO } from 'date-fns';

/**
 * Safely parse a numeric value. Returns null if not finite.
 */
export function toFiniteNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

/**
 * Format a number with Indian numbering system commas (lakhs/crores).
 * e.g. 1234567.89 -> "12,34,567.89"
 */
export function formatNumber(value, decimalsOrOptions = {}) {
  const num = toFiniteNumber(value);
  if (num === null) return '—';

  const options =
    typeof decimalsOrOptions === 'number'
      ? { decimals: decimalsOrOptions }
      : decimalsOrOptions;

  const { decimals, maximumFractionDigits, minimumFractionDigits } = options;

  const minDigits =
    typeof decimals === 'number'
      ? decimals
      : typeof minimumFractionDigits === 'number'
      ? minimumFractionDigits
      : 0;

  const maxDigits =
    typeof decimals === 'number'
      ? decimals
      : typeof maximumFractionDigits === 'number'
      ? maximumFractionDigits
      : 2;

  return new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: minDigits,
    maximumFractionDigits: Math.max(minDigits, maxDigits),
  }).format(num);
}

/**
 * Format INR currency in the Indian numbering system.
 * e.g. 1234.56 -> "₹1,234.56", 123456.78 -> "₹1,23,456.78"
 * With { compact: true }: formats large amounts in Lakhs (L), Crores (Cr), Lakh Crores (L Cr).
 */
export function formatCurrency(value, options = {}) {
  const num = toFiniteNumber(value);
  if (num === null) return '—';

  const { compact = false, decimals = 2, showPlus = false } = options;

  if (compact) {
    const abs = Math.abs(num);
    const sign = num < 0 ? '-' : showPlus && num > 0 ? '+' : '';

    if (abs >= 1e12) {
      return `${sign}₹${(abs / 1e12).toFixed(2)}L Cr`;
    }
    if (abs >= 1e7) {
      return `${sign}₹${formatNumber(abs / 1e7, { decimals: 2 })} Cr`;
    }
    if (abs >= 1e5) {
      return `${sign}₹${formatNumber(abs / 1e5, { decimals: 2 })} L`;
    }
    if (abs >= 1e3) {
      return `${sign}₹${formatNumber(abs / 1e3, { decimals: 2 })} K`;
    }
    return `${sign}₹${formatNumber(abs, { decimals })}`;
  }

  const formatted = new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(Math.abs(num));

  if (num < 0) return `-${formatted}`;
  if (showPlus && num > 0) return `+${formatted}`;
  return formatted;
}

/**
 * Convenience formatter for compact INR values like Market Cap.
 */
export function formatCompactCurrency(value) {
  return formatCurrency(value, { compact: true });
}

/**
 * Format percentage with explicit sign.
 * e.g. 2.34 -> "+2.34%", -1.23 -> "-1.23%"
 */
export function formatPercent(value, decimals = 2) {
  const num = toFiniteNumber(value);
  if (num === null) return '—';

  const fixed = Math.abs(num).toFixed(decimals);
  if (num > 0) return `+${fixed}%`;
  if (num < 0) return `-${fixed}%`;
  return `${(0).toFixed(decimals)}%`;
}

/**
 * Format trading volume using Indian units (L for Lakhs, Cr for Crores).
 * e.g. 1230000 -> "12.3L", 12000000 -> "1.2Cr"
 */
export function formatVolume(value) {
  const num = toFiniteNumber(value);
  if (num === null) return '—';

  const abs = Math.abs(num);
  const sign = num < 0 ? '-' : '';

  if (abs >= 1e7) {
    const formatted = (abs / 1e7).toFixed(2).replace(/\.?0+$/, '');
    return `${sign}${formatted}Cr`;
  }
  if (abs >= 1e5) {
    const formatted = (abs / 1e5).toFixed(1).replace(/\.0$/, '');
    return `${sign}${formatted}L`;
  }
  if (abs >= 1e3) {
    const formatted = (abs / 1e3).toFixed(1).replace(/\.0$/, '');
    return `${sign}${formatted}K`;
  }
  return `${sign}${formatNumber(abs, 0)}`;
}

/**
 * Parse a date string, timestamp, or Date instance safely.
 */
export function parseDateSafe(date) {
  if (!date) return null;
  if (date instanceof Date) {
    return isValid(date) ? date : null;
  }
  if (typeof date === 'number') {
    const ms = date < 1e12 ? date * 1000 : date;
    const parsed = new Date(ms);
    return isValid(parsed) ? parsed : null;
  }
  if (typeof date === 'string') {
    const isoParsed = parseISO(date);
    if (isValid(isoParsed)) return isoParsed;
    const fallback = new Date(date);
    return isValid(fallback) ? fallback : null;
  }
  return null;
}

/**
 * Format date to Indian financial display format, e.g. "28 Nov 2026".
 */
export function formatDate(date, pattern = 'dd MMM yyyy') {
  const parsed = parseDateSafe(date);
  if (!parsed) return '—';
  return format(parsed, pattern);
}

/**
 * Format date and time, e.g. "28 Nov 2026, 15:30".
 */
export function formatDateTime(date) {
  return formatDate(date, 'dd MMM yyyy, HH:mm');
}

/**
 * Return Tailwind text color class based on numeric change value.
 */
export function getChangeColor(value) {
  const num = toFiniteNumber(value);
  if (num === null || num === 0) return 'text-gray-400';
  return num > 0 ? 'text-green-400' : 'text-red-400';
}

/**
 * Return Tailwind badge background + text + border classes based on change value.
 */
export function getChangeBadgeClasses(value) {
  const num = toFiniteNumber(value);
  if (num === null || num === 0) {
    return 'bg-gray-800 text-gray-300 border-gray-700';
  }
  return num > 0
    ? 'bg-emerald-500/10 text-green-400 border-emerald-500/20'
    : 'bg-red-500/10 text-red-400 border-red-500/20';
}
