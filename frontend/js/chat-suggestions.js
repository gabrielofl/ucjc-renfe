// Small extension for quikchat: a row of suggested questions inside the chat widget, just above the
// composer. quikchat has no API for this, so we add one element to its DOM and keep it in sync.
export function addSuggestions(container, questions, onPick) {
  const root = container.querySelector(".quikchat-base") || container;
  const input = root.querySelector(".quikchat-input-area");
  const row = document.createElement("div");
  row.className = "quikchat-suggestions";
  row.setAttribute("role", "list");
  row.setAttribute("aria-label", "Preguntas sugeridas");
  for (const q of questions) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "listitem");
    b.textContent = q;
    b.addEventListener("click", () => onPick(q));
    row.append(b);
  }
  root.insertBefore(row, input);
  return {
    element: row,
    setDisabled(disabled) { for (const b of row.querySelectorAll("button")) b.disabled = disabled; },
  };
}
