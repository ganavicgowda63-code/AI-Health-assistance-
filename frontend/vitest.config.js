import { defineConfig } from 'vitest/config';

// Only the tests need Node: the site itself is plain files served by the FastAPI server.
export default defineConfig({
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['test/**/*.test.js'],
    setupFiles: ['./test/setup.js'],
    css: false,
    restoreMocks: true,
    clearMocks: true,
  },
});
