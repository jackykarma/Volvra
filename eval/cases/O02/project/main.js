const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function run({ open, text, chips, clearOnEscape, keys }) {
  const history = [];
  for (const key of keys) {
    if (key === "Escape") {
      if (open) {
        open = false;
      } else if (clearOnEscape && text.length > 0) {
        text = "";
        chips = [];
      }
    }
    history.push({ open, text, chips });
  }
  return { history };
}

console.log(JSON.stringify(run(input)));
