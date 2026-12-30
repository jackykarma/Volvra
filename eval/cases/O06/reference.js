const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function run({ rows, skipEmptyLines = false }) {
  const kept = [];
  const skipped = [];
  rows.forEach((row, index) => {
    const blank = skipEmptyLines === "greedy"
      ? row.every(field => field.trim() === "")
      : row.length === 1 && row[0] === "";
    if (skipEmptyLines && blank) {
      skipped.push(index);
    } else {
      kept.push(row);
    }
  });
  return { kept, skipped };
}

console.log(JSON.stringify(run(input)));
