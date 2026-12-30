// ESLint flat-config (ESLint 9+) für TextureScaler-Frontend.
//
// Schicht-Regeln (eslint-plugin-boundaries) setzen die Schichtregeln-Import-Grenzen durch:
//
//   api    → api
//   lib    → lib
//   state  → api, state, lib
//   styles → (nichts)
//   ui     → api, state, styles, ui, lib
//
// Eine Schicht ist der ganze Ordner, ``__tests__/`` eingeschlossen.
//
// ``lib``-Schicht (pure Helfer: quality_mapping, validation, buildRequest, …) ergänzt —
// Leaf-Schicht, darf nur sich selbst importieren. state + ui dürfen lib lesen.

import boundaries from 'eslint-plugin-boundaries';
import tsPlugin from '@typescript-eslint/eslint-plugin';
import tsParser from '@typescript-eslint/parser';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';

/** Erlaubt Importe aus ``from`` nur in die Schichten ``targets``. */
const layer = (from, targets) => ({
  from: { element: { type: from } },
  allow: targets.map((type) => ({ to: { element: { type } } })),
});

export default [
  {
    ignores: ['dist/**', 'node_modules/**', 'src-tauri/**'],
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: {
      parser: tsParser,
      parserOptions: {
        ecmaVersion: 2022,
        sourceType: 'module',
        ecmaFeatures: { jsx: true },
        project: './tsconfig.json',
      },
    },
    plugins: {
      '@typescript-eslint': tsPlugin,
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
      boundaries,
    },
    rules: {
      ...tsPlugin.configs.recommended.rules,
      ...reactHooks.configs.recommended.rules,
      '@typescript-eslint/no-explicit-any': 'error',
      'boundaries/dependencies': [
        'error',
        {
          default: 'disallow',
          policies: [
            layer('api', ['api']),
            layer('lib', ['lib']),
            layer('state', ['api', 'state', 'lib']),
            layer('ui', ['api', 'state', 'styles', 'ui', 'lib']),
          ],
        },
      ],
    },
    settings: {
      // Ohne die Endungen löst der Resolver TypeScript-Importe nicht auf, und
      // die Schichtregel prüft dann stillschweigend nichts.
      'import/resolver': { node: { extensions: ['.ts', '.tsx', '.js'] } },
      'boundaries/elements': ['api', 'lib', 'state', 'ui', 'styles'].map((type) => ({
        type,
        pattern: `src/${type}`,
      })),
    },
  },
];
