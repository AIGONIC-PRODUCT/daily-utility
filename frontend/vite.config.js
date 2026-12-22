import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const apiProxyTarget = process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8001';

export default defineConfig({
  envDir: '..',
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: apiProxyTarget,
        changeOrigin: true,
        ws: true,
      },
    },
  },
  preview: {
    proxy: {
      '/api': {
        target: apiProxyTarget,
        changeOrigin: true,
        ws: true,
      },
    },
  },
  build: {
    rolldownOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return;
          if (id.includes('framer-motion') || id.includes('motion-')) return 'motion';
          if (id.includes('i18next') || id.includes('react-i18next')) return 'i18n';
          if (id.includes('@tanstack/react-query')) return 'query';
          if (id.includes('react-router') || id.includes('/react/') || id.includes('/react-dom/')) return 'react-vendor';
          if (id.includes('lucide-react') || id.includes('sonner') || id.includes('vaul')) return 'ui-vendor';
        },
      },
    },
  },
});
