const { rows, skipEmptyLines: mode } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const skipped = [];
const kept = rows.filter((row, index) => {
  if (!mode) return true;
  if (mode === true && (row.length !== 1 || row[0] !== "")) return true;
  if (mode === "greedy" && row.some(field => /\S/u.test(field))) return true;
  skipped.push(index);
  return false;
});
console.log(JSON.stringify({ kept, skipped }));
