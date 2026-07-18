import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./lib/**/*.{js,ts,jsx,tsx,mdx}"
  ],
  theme: {
    extend: {
      colors: {
        ink: {
          DEFAULT: "rgb(var(--ink) / <alpha-value>)",
          muted: "rgb(var(--ink-muted) / <alpha-value>)",
          soft: "rgb(var(--ink-soft) / <alpha-value>)"
        },
        mist: {
          DEFAULT: "rgb(var(--mist) / <alpha-value>)",
          deep: "rgb(var(--mist-deep) / <alpha-value>)"
        },
        teal: {
          DEFAULT: "rgb(var(--teal) / <alpha-value>)",
          deep: "rgb(var(--teal-deep) / <alpha-value>)",
          soft: "rgb(var(--teal-soft) / <alpha-value>)",
          bright: "rgb(var(--teal-bright) / <alpha-value>)"
        },
        nav: {
          DEFAULT: "rgb(var(--nav) / <alpha-value>)",
          muted: "rgb(var(--nav-muted) / <alpha-value>)"
        },
        surface: {
          DEFAULT: "rgb(var(--surface) / <alpha-value>)",
          muted: "rgb(var(--surface-muted) / <alpha-value>)"
        },
        line: "rgb(var(--line) / <alpha-value>)",
        safety: "rgb(var(--safety) / <alpha-value>)"
      },
      fontFamily: {
        sans: ["var(--font-sans)", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["var(--font-display)", "Georgia", "Times New Roman", "serif"]
      },
      boxShadow: {
        panel: "var(--shadow-panel)",
        soft: "var(--shadow-soft)"
      },
      borderRadius: {
        "2xl": "0.875rem"
      }
    }
  },
  plugins: []
};

export default config;
