// ESLint for the dashboard's browser scripts (CI runs `npx eslint frontend/js`). The scripts are plain <script>
// files sharing a few globals in load order (core.js defines App, charts.js Charts, timebar.js Timebar; d3 and
// topojson come from frontend/vendor). Errors are the mistakes that break a page (an undefined name, a duplicate
// key, unreachable code); matters of style are warnings.
import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["frontend/vendor/**"] },
  js.configs.recommended,
  {
    files: ["frontend/js/**/*.js"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "script",
      globals: {
        ...globals.browser,
        App: "writable", Charts: "readonly", Timebar: "readonly", Bubbles: "readonly", d3: "readonly", topojson: "readonly",
        showDocId: "readonly",       // sources.js: the extraction viewer, also opened from a story on the News page
      },
    },
    rules: {
      "no-redeclare": ["error", { builtinGlobals: false }],      // core.js defines App, which the others use
      "no-unused-vars": ["warn", { vars: "local", args: "none", caughtErrors: "none" }],
      "no-empty": ["error", { allowEmptyCatch: true }],
      "no-useless-escape": "warn",
    },
  },
];
