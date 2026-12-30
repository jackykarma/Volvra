"use strict";

const fs = require("node:fs");

function solve({ events }) {
  const waiting = { enabled: false, retry: false };
  const success = { enabled: true, retry: false };
  const states = {
    headers: waiting, chunk: waiting, retry: waiting,
    fail: { enabled: false, retry: true },
    array: success, empty: success
  };
  return events.map(event => states[event]);
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(solve(input)));
