import type { Config } from "tailwindcss";
export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#08090c", 900: "#0c0e13", 850: "#11141b", 800: "#161a23", 700: "#1f2430", 600: "#2b3140" },
        mist: { 400: "#8b93a7", 300: "#aeb6c8", 200: "#d3d9e6", 100: "#eef1f7" },
        original: { DEFAULT: "#3ddc97", dim: "#1b5c46" },
        derivative: { DEFAULT: "#f6c453", dim: "#5e4a17" },
        copy: { DEFAULT: "#ff6b6b", dim: "#5e2222" },
        accent: { DEFAULT: "#6ea8fe", dim: "#1e3a5f" },
      },
      fontFamily: { mono: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"] },
    },
  },
  plugins: [],
} satisfies Config;
