"use strict";

const fs = require("node:fs");

function solve({ orders }) {
  const buckets = new Map();
  for (const { id, total_cents } of orders) {
    if (!buckets.has(total_cents)) buckets.set(total_cents, []);
    buckets.get(total_cents).push(id);
  }
  return [...buckets.keys()].sort((a, b) => b - a).flatMap(price => buckets.get(price));
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(solve(input)));
