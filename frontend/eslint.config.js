import tseslint from 'typescript-eslint';
export default [{
  files: ['src/**/*.{ts,tsx}'],
  languageOptions: {parser: tseslint.parser, parserOptions: {ecmaFeatures: {jsx: true}}},
  rules: {'no-debugger': 'error', 'no-duplicate-case': 'error'}
}];
