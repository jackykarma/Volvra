"use strict";

const fs = require("node:fs");

function solve({ events }) {
  let enabled = false;
  let retry = false;
  return events.map(event => {
    if (event === "retry") {
      enabled = false;
      retry = false;
    } else if (event === "fail") {
      enabled = false;
      retry = true;
    } else if (event === "headers" || event === "array" || event === "empty") {
      enabled = true;
    }
    return { enabled, retry };
  });
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(solve(input)));
