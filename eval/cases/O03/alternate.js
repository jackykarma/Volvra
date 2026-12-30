const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const from = new Date(input.start);
const to = new Date(input.end);

function monthNumber(date) {
  return date.getUTCFullYear() * 12 + date.getUTCMonth();
}

const tomorrow = new Date(to.getTime() + 86400000);
const lastOfMonth = tomorrow.getUTCDate() === 1;
let months = monthNumber(to) - monthNumber(from);
if (!lastOfMonth && to.getUTCDate() < from.getUTCDate()) months--;
console.log(JSON.stringify({ months }));
