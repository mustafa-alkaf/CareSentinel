import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import { accessibleTheme } from './theme-contrast';
export default defineConfig({
  // The theme's own colours are rewritten as it loads; see theme-contrast.ts for why an
  // override stylesheet cannot do this job.
  plugins: [accessibleTheme(), react()],
  test: {
    environment: 'jsdom',
    setupFiles: './tests/setup.ts',
    exclude: ['tests/e2e/**', 'node_modules/**'],
  },
});
