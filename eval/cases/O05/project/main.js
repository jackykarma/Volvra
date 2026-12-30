const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function run({ operation, values, factor }) {
  const entries = Object.entries(values);
  const result = entries.map(([, value]) => value * factor);
  return { result };
}

console.log(JSON.stringify(run(input)));
