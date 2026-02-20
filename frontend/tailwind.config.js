/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        /* ── New CSS-var-based semantic tokens (alpha-compatible) ── */
        background: "hsl(var(--background) / <alpha-value>)",
        foreground: "hsl(var(--foreground) / <alpha-value>)",

        card: {
          DEFAULT: "hsl(var(--card) / <alpha-value>)",
          foreground: "hsl(var(--card-foreground) / <alpha-value>)",
        },
        popover: {
          DEFAULT: "hsl(var(--popover) / <alpha-value>)",
          foreground: "hsl(var(--popover-foreground) / <alpha-value>)",
        },
        primary: {
          DEFAULT: "hsl(var(--primary) / <alpha-value>)",
          foreground: "hsl(var(--primary-foreground) / <alpha-value>)",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary) / <alpha-value>)",
          foreground: "hsl(var(--secondary-foreground) / <alpha-value>)",
        },
        muted: {
          DEFAULT: "hsl(var(--muted) / <alpha-value>)",
          foreground: "hsl(var(--muted-foreground) / <alpha-value>)",
        },
        accent: {
          DEFAULT: "hsl(var(--accent) / <alpha-value>)",
          foreground: "hsl(var(--accent-foreground) / <alpha-value>)",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive) / <alpha-value>)",
          foreground: "hsl(var(--destructive-foreground) / <alpha-value>)",
        },
        border: "hsl(var(--border) / <alpha-value>)",
        input: "hsl(var(--input) / <alpha-value>)",
        ring: "hsl(var(--ring) / <alpha-value>)",

        "accent-amber": "hsl(var(--accent-amber) / <alpha-value>)",
        "accent-magenta": "hsl(var(--accent-magenta) / <alpha-value>)",
        "accent-red": "hsl(var(--accent-red) / <alpha-value>)",

        /* ── Legacy backward-compatible aliases (mapped to CSS vars) ── */
        /* These will be removed in Commit 7 after grep confirms zero usage */
        "primary-hover": "hsl(var(--primary) / 0.85)",
        "background-light": "hsl(var(--background) / <alpha-value>)",
        "background-dark": "hsl(var(--background) / <alpha-value>)",
        "card-dark": "hsl(var(--card) / <alpha-value>)",
        "card-surface": "hsl(var(--secondary) / <alpha-value>)",
        "text-secondary": "hsl(var(--muted-foreground) / <alpha-value>)",
        "text-main": "hsl(var(--foreground) / <alpha-value>)",
        "text-muted": "hsl(var(--muted-foreground) / <alpha-value>)",
        "panel-dark": "hsl(var(--muted) / <alpha-value>)",
        "panel-highlight": "hsl(var(--muted) / <alpha-value>)",
      },
      borderRadius: {
        lg: "12px",
        md: "10px",
        sm: "8px",
      },
      boxShadow: {
        soft: "0 10px 25px rgba(0,0,0,0.25)",
      },
    },
  },
  plugins: [],
};
