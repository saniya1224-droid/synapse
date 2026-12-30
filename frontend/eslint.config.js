import js from "@eslint/js";
import hooks from "eslint-plugin-react-hooks";
import ts from "typescript-eslint";

export default ts.config(
  { ignores: ["dist"] },
  js.configs.recommended,
  ts.configs.strict,
  hooks.configs.flat.recommended,
  {
    files: ["scripts/*.mjs"],
    languageOptions: {
      // They run in Node, and hand some functions to the browser.
      globals: Object.fromEntries(
        ["Buffer", "URL", "console", "performance", "process", "document", "getComputedStyle", "window"].map((name) => [name, "readonly"]),
      ),
    },
  },
);
