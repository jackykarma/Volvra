"use strict";

const fs = require("node:fs");

function solve({ orders, actions }) {
  let status = "";
  let mode = "original";
  function view() {
    const rows = orders.filter(order => !status || order.status === status);
    const direction = { original: 0, asc: 1, desc: -1 }[mode];
    if (direction) rows.sort((a, b) => direction * (a.total_cents - b.total_cents));
    return { mode, ids: rows.map(order => order.id) };
  }

  const views = [view()];
  for (const action of actions) {
    if (action !== "sort") status = action.status;
    else mode = { original: "asc", asc: "desc", desc: "original" }[mode];
    views.push(view());
  }
  return views;
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(solve(input)));
