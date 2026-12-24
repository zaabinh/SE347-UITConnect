const colors = require('tailwindcss/colors');

const themeColor = (name, fallback) => `rgb(var(--${name}, ${fallback}) / <alpha-value>)`;
const adaptivePalette = (name, palette) => Object.fromEntries(
  Object.entries(palette).map(([shade, hex]) => [
    shade,
    themeColor(`${name}-${shade}`, hex.match(/[a-f\d]{2}/gi).map((channel) => parseInt(channel, 16)).join(' ')),
  ])
);

/** @type {import('tailwindcss').Config} */
const config = {
  darkMode: 'class',
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
    './features/**/*.{js,ts,jsx,tsx,mdx}',
    './shared/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      colors: {
        forum: {
          bg: themeColor('app-bg-color', '244 248 255'),
          surface: themeColor('surface', '255 255 255'),
          navigation: themeColor('navigation', '224 235 252'),
          primary: '#376BB4',
          secondary: '#5A8CFF',
          accent: '#DCE9FF',
          text: themeColor('ink-900', '9 17 31'),
        },
        uit: {
          50: themeColor('uit-50', '242 247 255'),
          100: themeColor('uit-100', '229 238 255'),
          200: themeColor('uit-200', '199 219 255'),
          300: themeColor('uit-300', '158 192 255'),
          400: '#70A3FF',
          500: '#376BB4',
          600: '#2457E6',
          700: '#1C44B4',
          800: '#18378F',
          900: '#142A68',
        },
        slate: adaptivePalette('slate', colors.slate),
        ink: adaptivePalette('ink', {
          50: '#F8FAFC',
          100: '#F0F4FA',
          200: '#D8E0EC',
          300: '#B3C0D1',
          400: '#5F728D',
          500: '#596C87',
          600: '#41526B',
          700: '#2C3A4E',
          800: '#1B2433',
          900: '#0D1523',
        }),
        ai: {
          cyan: '#48C8FF',
          mint: '#59D7B8',
          violet: '#88A8FF',
        },
      },
      // Brand fills stay blue; text using the same shades adapts for contrast.
      textColor: {
        'forum-primary': themeColor('link', '55 107 180'),
        uit: {
          600: themeColor('link', '36 87 230'),
          700: themeColor('link', '28 68 180'),
          800: themeColor('link', '24 55 143'),
        },
      },
      boxShadow: {
        card: 'var(--shadow-card)',
        float: 'var(--shadow-float)',
      },
      animation: {
        'fade-in': 'fadeIn 0.2s ease-out',
        rise: 'rise 0.35s cubic-bezier(0.16, 1, 0.3, 1) backwards',
        expand: 'expand 0.28s cubic-bezier(0.16, 1, 0.3, 1)',
        fill: 'fill 1.2s 0.7s cubic-bezier(0.16, 1, 0.3, 1) backwards',
        gradient: 'gradient 3s ease-in-out infinite',
        float: 'float 6s ease-in-out infinite',
        'pulse-soft': 'pulseSoft 2.6s ease-in-out infinite',
      },
      keyframes: {
        fadeIn: { from: { opacity: '0' } },
        rise: { from: { opacity: '0', transform: 'translateY(16px)' } },
        expand: { from: { gridTemplateRows: '0fr', opacity: '0' }, to: { gridTemplateRows: '1fr', opacity: '1' } },
        fill: { from: { transform: 'scaleX(0)' } },
        gradient: {
          '0%, 100%': { backgroundPosition: '0% 50%' },
          '50%': { backgroundPosition: '100% 50%' },
        },
        float: {
          '0%, 100%': { transform: 'translateY(0px)' },
          '50%': { transform: 'translateY(-10px)' },
        },
        pulseSoft: {
          '0%, 100%': { opacity: '0.9', transform: 'scale(1)' },
          '50%': { opacity: '1', transform: 'scale(1.02)' },
        },
      },
    },
  },
  plugins: [],
};

module.exports = config;
