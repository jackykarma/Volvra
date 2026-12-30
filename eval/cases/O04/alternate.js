const { left, right } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function same(a, b) {
  if (a === b) return true;
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
  return a.every((value, index) => same(value, b[index]));
}

const equal = left.length === right.length &&
  left.every(item => right.some(candidate => same(item, candidate)));
console.log(JSON.stringify({ equal }));
