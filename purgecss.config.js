module.exports = {
  content: [
    "./templates/**/*.html"
  ],
  css: [
    "./static/css/app.css"
  ],
  safelist: {
    standard: [
      "alert-danger",
      "alert-warning",
      "alert-success",
      "alert-info",
      "badge",
      "bg-success",
      "bg-warning",
      "bg-secondary",
      "bg-primary",
      "text-dark",
      "mark"
    ]
  }
};
