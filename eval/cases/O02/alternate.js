const data = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function step(state, key) {
  if (key !== "Escape") return state;
  if (state.open) return { ...state, open: false };
  if (!data.clearOnEscape) return state;
  return { open: false, chips: [], text: "" };
}

const { open, text, chips } = data;
const initial = { open, text, chips };
const history = data.keys.reduce((list, key) => {
  list.push(step(list.at(-1) ?? initial, key));
  return list;
}, []);
console.log(JSON.stringify({ history }));
