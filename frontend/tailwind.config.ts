import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        surface: { light: "#F8FAFC", dark: "#0F172A" },
        card: { light: "#FFFFFF", dark: "#1E293B" },
        border: { light: "#E2E8F0", dark: "#334155" },
        muted: { light: "#475569", dark: "#94A3B8" },
        accent: { DEFAULT: "#6366F1", hover: "#4F46E5" },
        verified: "#10B981",
      },
    },
  },
  plugins: [],
} satisfies Config;
