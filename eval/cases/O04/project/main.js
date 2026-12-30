const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function encode(item) {
  if (!Array.isArray(item)) return JSON.stringify(item);
  const values = item.map(encode).sort();
  return "[" + values.join(",") + "]";
}

function run({ left, right }) {
  const a = left.map(encode).sort();
  const b = right.map(encode).sort();
  return { equal: a.length === b.length && a.every((value, i) => value === b[i]) };
}

console.log(JSON.stringify(run(input)));
