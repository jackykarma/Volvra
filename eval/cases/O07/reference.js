const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function configure(defaults, request) {
  return {
    path: defaults.basePath + request.path,
    mode: request.mode ?? defaults.mode ?? "brackets",
    params: request.params
  };
}

function encode(params, mode) {
  const parts = [];
  for (const [key, value] of Object.entries(params)) {
    if (typeof value === "object") {
      if (mode === "json") {
        const encoded = encodeURIComponent(JSON.stringify(value)).replaceAll("%3A", ":");
        parts.push(key + "=" + encoded);
        continue;
      }
      for (const [name, item] of Object.entries(value)) {
        parts.push(key + "[" + name + "]=" + encodeURIComponent(item));
      }
    } else {
      parts.push(key + "=" + encodeURIComponent(value));
    }
  }
  return parts.join("&");
}

function run({ defaults, requests }) {
  const urls = requests.map(request => {
    const options = configure(defaults, request);
    const query = encode(options.params, options.mode);
    return query ? options.path + "?" + query : options.path;
  });
  return { urls };
}

console.log(JSON.stringify(run(input)));
