import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        surface: { light: "#F8FAFC", dark: "#131314" },
        card: { light: "#FFFFFF", dark: "#1e1f20" },
        // Secondary elevated surface: hover states, list rows, message
        // bubbles — Gemini's dark UI layers a slightly lighter neutral gray
        // over its near-black base rather than reusing the card color.
        elevated: { light: "#F1F5F9", dark: "#282a2c" },
        border: { light: "#E2E8F0", dark: "#3c4043" },
        muted: { light: "#475569", dark: "#9aa0a6" },
        // Primary readable text in dark mode — a soft light gray, not pure
        // white, matching Google's Material dark-theme text token.
        ink: { light: "#0F172A", dark: "#e8eaed" },
        accent: { DEFAULT: "#6366F1", hover: "#4F46E5" },
        verified: "#10B981",
      },
    },
  },
  plugins: [],
} satisfies Config;
