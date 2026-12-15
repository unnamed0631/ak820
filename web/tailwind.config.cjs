/** @type {import("tailwindcss").Config} */
module.exports = {
  content: ["./index.html", "./app.ts"],
  theme: {
    extend: {
      colors: {
        canvas: "#0e1014",
        "border-strong": "#414958",
        focus: "#ff9b94",
        "accent-hover": "#b42318",
        ink: {
          DEFAULT: "#0f1115",
          panel: "#181b21",
          panel2: "#222630",
          border: "#303641",
          text: "#f1f4f8",
          muted: "#a3adbe",
        },
        accent: {
          DEFAULT: "#d92d20",
          light: "#ff8a80",
        },
        good: "#6ee7a8",
        bad: "#ff8a80",
      },
      borderRadius: {
        panel: "10px",
      },
      fontFamily: {
        sans: ["ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
      },
    },
  },
  plugins: [],
};
