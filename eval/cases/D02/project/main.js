"use strict";

const fs = require("node:fs");

function solve({ orders }) {
  const rows = orders.slice();
  rows.sort((a, b) => a.total_cents - b.total_cents).reverse();
  return rows.map(row => row.id);
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(solve(input)));
