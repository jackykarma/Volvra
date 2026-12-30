const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

const configure = require("./config");
const encode = require("./query");

function run({ defaults, requests }) {
  const urls = requests.map(request => {
    const options = configure(defaults, request);
    const query = encode(options.params);
    return query ? options.path + "?" + query : options.path;
  });
  return { urls };
}

console.log(JSON.stringify(run(input)));
