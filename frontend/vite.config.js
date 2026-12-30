import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '..', '');
  const apiPort = env.API_PORT || process.env.API_PORT || '8001';
  const apiProxyTarget = env.VITE_API_PROXY_TARGET || process.env.VITE_API_PROXY_TARGET || `http://127.0.0.1:${apiPort}`;

  return {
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
  };
});
