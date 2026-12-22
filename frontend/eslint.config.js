import js from '@eslint/js';
import tseslint from 'typescript-eslint';
import hooks from 'eslint-plugin-react-hooks';
export default tseslint.config(
  {
    ignores: [
      'src/shared/api/generated.ts',
      'src/shared/api/generated-validator*',
      'src/shared/api/matters-generated*',
      'src/shared/api/session-generated*',
      'src/shared/api/reports-generated*',
      'src/shared/api/viewer-generated*',
      'src/shared/api/intake-generated*',
      'src/shared/api/source-upload-generated*',
      'src/shared/api/organizations-generated*',
      'src/shared/api/created-generated*',
      'src/shared/api/confirmation-generated*',
      'src/shared/api/review-ledger-generated*',
      'src/shared/api/draft-excerpt-generated*',
      'src/shared/api/review-command-generated*',
      'src/shared/api/docx-locator-v1-generated*',
      'src/shared/api/correction-preview-v1-generated*',
      'src/shared/api/correction-commit-v1-generated*',
      'src/shared/api/clearbrief-review-generated*',
      'src/shared/api/clearbrief-receipt-generated*',
      'src/shared/api/clearbrief-command-generated*',
      'src/shared/api/offline-pack-generated*',
      'src/shared/api/legal-references-generated*',
      'src/shared/api/legal-passage-generated*',
      'src/shared/api/exhibit-references-generated*',
      'src/shared/api/conditions-*-generated*',
      'src/shared/api/condition-matches-generated*',
      'src/shared/api/source-rights-generated*',
      'src/shared/api/source-rights-command-generated*',
      'src/shared/api/source-rights-receipt-generated*',
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    plugins: { 'react-hooks': hooks },
    rules: {
      ...hooks.configs.recommended.rules,
      '@typescript-eslint/no-explicit-any': 'error',
    },
  },
  {
    files: ['**/*.{js,mjs}'],
    languageOptions: {
      globals: { process: 'readonly', console: 'readonly', URL: 'readonly' },
    },
  },
);
