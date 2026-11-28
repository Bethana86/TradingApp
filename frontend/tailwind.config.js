/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
  ],
  theme: {
    extend: {
      colors: {
        trading: {
          bg: '#030712',
          card: '#111827',
          elevated: '#1F2937',
          border: '#1F2937',
          bullish: '#10B981',
          bearish: '#EF4444',
          neutral: '#F59E0B',
          primary: '#3B82F6',
          ai: '#8B5CF6',
        },
      },
      fontFamily: {
        sans: ['system-ui', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Monaco', 'Consolas', 'monospace'],
      },
      boxShadow: {
        terminal: '0 4px 24px -4px rgba(0, 0, 0, 0.5)',
        glowGreen: '0 0 20px rgba(16, 185, 129, 0.15)',
        glowRed: '0 0 20px rgba(239, 68, 68, 0.15)',
        glowPurple: '0 0 20px rgba(139, 92, 246, 0.2)',
      },
    },
  },
  plugins: [],
};
