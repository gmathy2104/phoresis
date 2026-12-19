/** @type {import('tailwindcss').Config} */
module.exports = {
  // input.css disables automatic discovery so docs and tools cannot change the shipped CSS.
  content: [
    "./src/**/*.{html,py,js}",
    "!./src/**/vendor/**",
    "!./src/**/tests/**",
    "!./src/**/migrations/**",
  ],
  darkMode: ["selector", '[data-theme="dark"]'],
  theme: {
    extend: {},
  },
  plugins: [
    require("@tailwindcss/forms"),
    require("@tailwindcss/typography"),
    require("@tailwindcss/container-queries"),
  ],
};
