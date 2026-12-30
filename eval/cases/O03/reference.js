const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function run({ start, end }) {
  const [year, month, day] = start.split("-").map(Number);
  const [lastYear, lastMonth, lastDay] = end.split("-").map(Number);
  const elapsed = 12 * (lastYear - year) + lastMonth - month;
  const limit = new Date(Date.UTC(lastYear, lastMonth, 0)).getUTCDate();
  const incomplete = lastDay < Math.min(day, limit);
  return { months: elapsed - Number(incomplete) };
}

console.log(JSON.stringify(run(input)));
