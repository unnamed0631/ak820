/** @type {import("tailwindcss").Config} */
module.exports = {
  content: ["./index.html", "./app.ts"],
  theme: {
    extend: {
      colors: {
        ink: {
          DEFAULT: "#0d0f14",
          panel: "#171a21",
          panel2: "#1e222b",
          border: "#2a303d",
          text: "#e9edf5",
          muted: "#8b95a9",
        },
        accent: {
          DEFAULT: "#7c5cff",
          light: "#9f86ff",
        },
        good: "#6ee7a8",
        bad: "#ff7b72",
      },
      borderRadius: {
        panel: "14px",
      },
      fontFamily: {
        sans: ["ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
      },
    },
  },
  plugins: [],
};
