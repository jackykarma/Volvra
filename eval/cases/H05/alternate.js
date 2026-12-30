"use strict";

const fs = require("node:fs");

function solve({ orders, actions }) {
  const modes = ["original", "asc", "desc"];
  const byAmount = new Map();
  for (const row of orders) {
    if (!byAmount.has(row.total_cents)) byAmount.set(row.total_cents, []);
    byAmount.get(row.total_cents).push(row);
  }
  const amounts = [...byAmount.keys()].sort((x, y) => x - y);
  const ordered = [
    orders,
    amounts.flatMap(n => byAmount.get(n)),
    amounts.slice().reverse().flatMap(n => byAmount.get(n))
  ];
  let status = "";
  let index = 0;
  return [null, ...actions].map(action => {
    if (action === "sort") index = (index + 1) % modes.length;
    else if (action) status = action.status;
    const ids = ordered[index].filter(row => !status || row.status === status).map(row => row.id);
    return { mode: modes[index], ids };
  });
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(solve(input)));
