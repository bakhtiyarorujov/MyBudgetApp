/** Tailwind v3 config. Token names come from the Stitch screens; every colour
 *  is a CSS variable defined in static/src/input.css (light + .dark). */
const names = ["surface", "surface-dim", "surface-bright", "surface-container-lowest", "surface-container-low", "surface-container", "surface-container-high", "surface-container-highest", "on-surface", "on-surface-variant", "inverse-surface", "inverse-on-surface", "outline", "outline-variant", "primary", "on-primary", "primary-container", "on-primary-container", "on-action", "inverse-primary", "secondary", "on-secondary", "secondary-container", "on-secondary-container", "tertiary", "on-tertiary", "tertiary-container", "on-tertiary-container", "error", "on-error", "error-container", "on-error-container", "success","success-strong", "success-container", "on-success-container", "info", "info-container", "on-info-container", "primary-fixed", "primary-fixed-dim", "secondary-fixed", "secondary-fixed-dim", "tertiary-fixed", "tertiary-fixed-dim", "background", "on-background", "surface-variant"];

const colors = Object.fromEntries(
  names.map((n) => [n, `rgb(var(--c-${n}) / <alpha-value>)`])
);

module.exports = {
  darkMode: "class",
  content: ["./templates/**/*.html", "./apps/**/*.py", "./static/js/**/*.js"],
  theme: {
    extend: {
      screens: { desk: "960px" }, // sidebar layout above 960px, bottom nav below
      colors,
      borderRadius: { DEFAULT: "0.25rem", lg: "0.5rem", xl: "0.75rem", "2xl": "1rem", full: "9999px" },
      spacing: {
        "margin-mobile": "1rem", "space-xs": "0.25rem", "space-sm": "0.5rem", "space-md": "1rem",
        "space-lg": "1.5rem", "space-xl": "2.5rem", margin: "2rem", "gutter-mobile": "1rem", gutter: "1.5rem",
      },
      fontFamily: {
        anton: ["Anton", "Impact", "sans-serif"],
        outfit: ["Outfit", "system-ui", "sans-serif"],
        "display-hero": ["Anton", "Impact", "sans-serif"],
        "display-hero-mobile": ["Anton", "Impact", "sans-serif"],
        "headline-lg": ["Anton", "Impact", "sans-serif"],
        "headline-lg-mobile": ["Anton", "Impact", "sans-serif"],
        sans: ["Outfit", "system-ui", "sans-serif"],
        "headline-md": ["Outfit"], "headline-sm": ["Outfit"],
        "body-lg": ["Outfit"], "body-md": ["Outfit"], "body-sm": ["Outfit"],
        "label-lg": ["Outfit"], "label-md": ["Outfit"], "label-sm": ["Outfit"],
      },
      fontSize: {
        "display-hero": ["56px", { lineHeight: "64px", letterSpacing: "0.02em", fontWeight: "400" }],
        "display-hero-mobile": ["38px", { lineHeight: "44px", letterSpacing: "0.02em", fontWeight: "400" }],
        "headline-lg": ["32px", { lineHeight: "40px", letterSpacing: "0.03em", fontWeight: "400" }],
        "headline-lg-mobile": ["26px", { lineHeight: "32px", letterSpacing: "0.03em", fontWeight: "400" }],
        "headline-md": ["22px", { lineHeight: "28px", fontWeight: "700" }],
        "headline-sm": ["18px", { lineHeight: "24px", fontWeight: "600" }],
        "body-lg": ["16px", { lineHeight: "24px", fontWeight: "400" }],
        "body-md": ["14px", { lineHeight: "20px", fontWeight: "400" }],
        "body-sm": ["12px", { lineHeight: "16px", fontWeight: "400" }],
        "label-lg": ["14px", { lineHeight: "20px", fontWeight: "600" }],
        "label-md": ["12px", { lineHeight: "16px", letterSpacing: "0.02em", fontWeight: "600" }],
        "label-sm": ["11px", { lineHeight: "14px", letterSpacing: "0.04em", fontWeight: "700" }],
      },
      boxShadow: {
        card: "var(--shadow-card)",
        flyout: "var(--shadow-flyout)",
        modal: "var(--shadow-modal)",
        glow: "0 4px 14px rgba(255,107,0,0.35)",
        "glow-lg": "0 6px 20px rgba(255,107,0,0.45)",
      },
    },
  },
  plugins: [],
};
