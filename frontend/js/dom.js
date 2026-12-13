// Two helpers every module uses.
export const $ = (selector, root = document) => root.querySelector(selector);

// Escape text before putting it into HTML. All data from the API goes through this.
export const esc = (s = "") => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
