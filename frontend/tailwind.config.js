/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        // Base
        primary: "#28b684",
        "primary-hover": "#22a072",
        "background-light": "#f6f8f7",
        "background-dark": "#070a13",
        "card-dark": "#262e54",
        "text-secondary": "#95a4b9",

        // Superficie intermedia (cards/containers)
        "card-surface": "#1c2242",

        // Aliases usados por Settings/Admin (y reutilizables en Dashboard)
        "text-main": "#e6e9f2",
        "text-muted": "#95a4b9",
        "panel-dark": "#151a2d",
        "panel-highlight": "#0b1020",

        // Acentos
        "accent-amber": "#f6b73c",
        "accent-magenta": "#d946ef",
        "accent-red": "#f87171",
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
