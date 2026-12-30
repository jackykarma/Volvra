const { snapshots, sortDescFirst } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const numeric = snapshots[0]?.some(cell => typeof cell === "number");
const desc = sortDescFirst === undefined ? numeric : sortDescFirst;
const states = snapshots.map((_, i) => {
  if (i % 3 === 2) return "none";
  return (i % 3 === 0) === desc ? "desc" : "asc";
});
console.log(JSON.stringify({ states }));
