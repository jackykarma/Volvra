"use strict";

const fs = require("node:fs");

function solve({ orders, actions }) {
  let status = "";
  let mode = "original";
  function view() {
    const rows = orders.filter(order => !status || order.status === status);
    return { mode, ids: rows.map(order => order.id) };
  }

  const views = [view()];
  for (const action of actions) {
    if (action !== "sort") status = action.status;
    views.push(view());
  }
  return views;
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(solve(input)));
