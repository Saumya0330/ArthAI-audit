import type { Config } from "tailwindcss";
import animate from "tailwindcss-animate";

/**
 * Semantic tokens only. Every colour/font/radius is a CSS variable defined by the active
 * theme preset (src/styles/themes/<preset>.css). Components must never use hex values or
 * raw Tailwind palette colours (checked by scripts/check-tokens.mjs).
 */
const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  darkMode: ["class", '[data-theme="dark"]'],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    colors: {
      transparent: "transparent",
      current: "currentColor",
      paper: v("paper"),
      surface: v("surface"),
      sunk: v("surface-sunk"),
      rule: v("rule"),
      ink: v("ink"),
      muted: v("ink-muted"),
      "ledger-red": v("ledger-red"),
      "ink-blue": v("ink-blue"),
      "on-accent": v("on-accent"),
      ok: v("ok"),
      warn: v("warn"),
      danger: v("danger"),
      info: v("info"),
    },
    fontFamily: {
      ui: "var(--font-ui)",
      doc: "var(--font-doc)",
    },
    fontSize: {
      meta: ["12px", { lineHeight: "16px" }],
      table: ["13px", { lineHeight: "18px" }],
      body: ["14px", { lineHeight: "20px" }],
      lead: ["16px", { lineHeight: "24px" }],
      section: ["20px", { lineHeight: "28px" }],
      title: ["24px", { lineHeight: "32px" }],
      greeting: ["32px", { lineHeight: "40px" }],
    },
    borderRadius: {
      none: "0",
      input: "var(--radius-input)",
      panel: "var(--radius-panel)",
      dialog: "var(--radius-dialog)",
      full: "9999px",
    },
    extend: {
      height: { row: "var(--row-height)" },
      maxWidth: { prose: "80ch" },
      boxShadow: {
        overlay: "0 12px 32px -8px rgb(var(--shadow) / 0.28), 0 2px 6px rgb(var(--shadow) / 0.12)",
      },
      keyframes: {
        "tick-in": {
          from: { strokeDashoffset: "24", opacity: "0" },
          to: { strokeDashoffset: "0", opacity: "1" },
        },
      },
    },
  },
  plugins: [animate],
} satisfies Config;
