const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function run({ start, end }) {
  const [year, month, day] = start.split("-").map(Number);
  const [lastYear, lastMonth, lastDay] = end.split("-").map(Number);
  const elapsed = 12 * (lastYear - year) + lastMonth - month;
  const incomplete = lastDay < day;
  return { months: elapsed - Number(incomplete) };
}

console.log(JSON.stringify(run(input)));
