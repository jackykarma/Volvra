const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function run({ snapshots, sortDescFirst }) {
  let state = "none";
  const states = [];
  for (const rows of snapshots) {
    const descending = sortDescFirst ?? (typeof rows.find(value => value !== null) === "number");
    const cycle = descending ? ["desc", "asc", "none"] : ["asc", "desc", "none"];
    state = cycle[(cycle.indexOf(state) + 1) % cycle.length];
    states.push(state);
  }
  return { states };
}

console.log(JSON.stringify(run(input)));
