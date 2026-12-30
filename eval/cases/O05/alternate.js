const { values, operation, factor } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const result = operation === "map" ? [] : Object.create(null);
for (const key of Object.keys(values)) {
  const product = factor * values[key];
  if (Array.isArray(result)) result.push(product);
  else result[key] = product;
}
console.log(JSON.stringify({ result }));
