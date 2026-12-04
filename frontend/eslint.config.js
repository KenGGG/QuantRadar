import tseslint from 'typescript-eslint';
export default [
  ...tseslint.configs.recommended,
  {
    files: ['src/**/*.{ts,tsx}'],
    rules: { 'no-debugger': 'error', 'no-duplicate-case': 'error' },
  },
];
