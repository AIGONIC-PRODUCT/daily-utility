import { writeFile } from 'node:fs/promises';
import tokens from '../src/tokens/tokens.json' with { type: 'json' };

const kebab = (value) => value.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);
const toCssVars = (prefix, obj) => Object.entries(obj).map(([key, value]) => `  --${prefix}-${kebab(key)}: ${value};`).join('\n');

const cssColors = toCssVars('color', tokens.colors);
const cssDarkColors = toCssVars('color', tokens.darkColors);
const cssFonts = Object.entries(tokens.fontFamily).map(([key, value]) => `  --font-${kebab(key)}: ${value.map((font) => font.includes(' ') ? `"${font}"` : font).join(', ')};`).join('\n');
const cssRadii = toCssVars('radius', tokens.radius);
const cssShadows = toCssVars('shadow', tokens.shadow);
const cssDarkShadows = toCssVars('shadow', tokens.darkShadow);
const cssMotion = Object.entries(tokens.motion).filter(([key]) => key !== 'enter' && key !== 'exit').map(([key, value]) => `  --duration-${key}: ${value}ms;`).join('\n');

await writeFile(
  new URL('../src/tokens/tokens.css', import.meta.url),
  `:root, html[data-theme="light"] {\n  color-scheme: light;\n${cssColors}\n${cssFonts}\n${cssRadii}\n${cssShadows}\n${cssMotion}\n  --ease-enter: ${tokens.motion.enter};\n  --ease-exit: ${tokens.motion.exit};\n  --safe-top: env(safe-area-inset-top, 0px);\n  --safe-bottom: env(safe-area-inset-bottom, 0px);\n}\n\nhtml[data-theme="dark"] {\n  color-scheme: dark;\n${cssDarkColors}\n${cssDarkShadows}\n}\n`,
  'utf8',
);

await writeFile(
  new URL('../tailwind.config.js', import.meta.url),
  `import tokens from './src/tokens/tokens.json' with { type: 'json' };\n\nexport default {\n  content: ['./index.html', './src/**/*.{ts,tsx}'],\n  theme: { extend: { colors: { brand: { DEFAULT: tokens.colors.primary, deep: tokens.colors.primaryDeep, dark: tokens.colors.primaryDark }, navy: tokens.colors.navy, ink: tokens.colors.ink, body: tokens.colors.body, muted: tokens.colors.muted, canvas: tokens.colors.canvas, mint: tokens.colors.mint, success: tokens.colors.success, danger: tokens.colors.danger }, fontFamily: tokens.fontFamily, fontSize: tokens.fontSize, spacing: tokens.spacing, borderRadius: tokens.radius, boxShadow: tokens.shadow } },\n  plugins: [],\n};\n`,
  'utf8',
);
