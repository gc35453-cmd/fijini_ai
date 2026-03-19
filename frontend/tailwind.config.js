/** @type {import('tailwindcss').Config} */
import plugin from "tailwindcss/plugin";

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
          glow: "hsl(var(--primary-glow) / <alpha-value>)",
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
        success: {
          DEFAULT: "hsl(var(--success) / <alpha-value>)",
          foreground: "hsl(var(--success-foreground) / <alpha-value>)",
        },
        border: "hsl(var(--border) / <alpha-value>)",
        input: "hsl(var(--input) / <alpha-value>)",
        ring: "hsl(var(--ring) / <alpha-value>)",

        "accent-amber": "hsl(var(--accent-amber) / <alpha-value>)",
        "accent-magenta": "hsl(var(--accent-magenta) / <alpha-value>)",
        "accent-red": "hsl(var(--accent-red) / <alpha-value>)",
        "accent-cyan": "hsl(var(--accent-cyan) / <alpha-value>)",
        
        "panel-bg": "hsl(var(--panel-bg) / <alpha-value>)",
        "panel-border": "hsl(var(--panel-border) / <alpha-value>)",
      },
      borderRadius: {
        xl: "1rem",
        lg: "0.75rem",
        md: "0.5rem",
        sm: "0.25rem",
      },
      boxShadow: {
        'glass': '0 16px 42px rgba(0, 0, 0, 0.18)',
        'glass-sm': '0 10px 28px rgba(0, 0, 0, 0.16)',
        'glass-lg': '0 22px 64px rgba(0, 0, 0, 0.24)',
        'neon-primary': '0 0 10px hsl(var(--primary-glow)/0.4), 0 0 20px hsl(var(--primary-glow)/0.2)',
        'neon-success': '0 0 10px hsl(var(--success)/0.4), 0 0 20px hsl(var(--success)/0.2)',
        'neon-destructive': '0 0 10px hsl(var(--destructive)/0.5), 0 0 20px hsl(var(--destructive)/0.3)',
      },
      backgroundImage: {
        'gradient-radial': 'radial-gradient(var(--tw-gradient-stops))',
        'gradient-glass': 'linear-gradient(135deg, rgba(255, 255, 255, 0.05) 0%, rgba(255, 255, 255, 0) 100%)',
      },
      keyframes: {
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "fade-up": { from: { opacity: "0", transform: "translateY(12px)" }, to: { opacity: "1", transform: "translateY(0)" } },
        "slide-in-right": { from: { opacity: "0", transform: "translateX(20px)" }, to: { opacity: "1", transform: "translateX(0)" } },
        "scale-in": { from: { opacity: "0", transform: "scale(0.95)" }, to: { opacity: "1", transform: "scale(1)" } },
        "shimmer": { "0%": { backgroundPosition: "-200% 0" }, "100%": { backgroundPosition: "200% 0" } },
        "pulse-glow": { "0%, 100%": { boxShadow: "0 0 0 0 hsl(var(--primary) / 0)" }, "50%": { boxShadow: "0 0 16px 4px hsl(var(--primary) / 0.25)" } },
        "float": { "0%, 100%": { transform: "translateY(0)" }, "50%": { transform: "translateY(-6px)" } },
        "scanline": { "0%": { transform: "translateY(-100%)" }, "100%": { transform: "translateY(100%)" } }
      },
      animation: {
        "fade-in": "fade-in 0.4s cubic-bezier(0.16, 1, 0.3, 1)",
        "fade-up": "fade-up 0.5s cubic-bezier(0.16, 1, 0.3, 1) both",
        "slide-in-right": "slide-in-right 0.4s cubic-bezier(0.16, 1, 0.3, 1) both",
        "scale-in": "scale-in 0.3s cubic-bezier(0.16, 1, 0.3, 1) both",
        "shimmer": "shimmer 2.5s infinite linear",
        "pulse-glow": "pulse-glow 3s ease-in-out infinite",
        "float": "float 4s ease-in-out infinite",
        "scanline": "scanline 2s linear infinite",
      },
    },
  },
  plugins: [
    plugin(function({ addUtilities }) {
      addUtilities({
        '.glass': {
          backgroundColor: 'rgba(255, 255, 255, 0.035)',
          border: '1px solid rgba(255, 255, 255, 0.08)',
          backdropFilter: 'blur(14px)',
          boxShadow: '0 16px 42px rgba(0, 0, 0, 0.18)',
        },
        '.glass-dark': {
          backgroundColor: 'rgba(6, 10, 16, 0.42)',
          border: '1px solid rgba(255, 255, 255, 0.06)',
          backdropFilter: 'blur(18px)',
          boxShadow: '0 18px 48px rgba(0, 0, 0, 0.24)',
        },
        '.glass-panel': {
          backgroundColor: 'hsl(var(--panel-bg) / 0.9)',
          border: '1px solid hsl(var(--panel-border) / 1)',
          backdropFilter: 'blur(18px)',
          boxShadow: '0 22px 64px rgba(0, 0, 0, 0.24)',
        },
      })
    })
  ],
};
