import tokens from './src/tokens/tokens.json' with { type: 'json' };

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: { extend: { colors: { brand: { DEFAULT: tokens.colors.primary, deep: tokens.colors.primaryDeep, dark: tokens.colors.primaryDark }, navy: tokens.colors.navy, ink: tokens.colors.ink, body: tokens.colors.body, muted: tokens.colors.muted, canvas: tokens.colors.canvas, mint: tokens.colors.mint, success: tokens.colors.success, danger: tokens.colors.danger }, fontFamily: tokens.fontFamily, fontSize: tokens.fontSize, spacing: tokens.spacing, borderRadius: tokens.radius, boxShadow: tokens.shadow } },
  plugins: [],
};
