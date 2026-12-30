const { defaults, requests } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

function serialize([name, value], format) {
  if (typeof value !== "object") return [name + "=" + encodeURIComponent(value)];
  if (format === "json") {
    const json = JSON.stringify(value);
    return [name + "=" + json.split(":").map(encodeURIComponent).join(":")];
  }
  return Object.keys(value).map(k => name + "[" + k + "]=" + encodeURIComponent(value[k]));
}

const urls = [];
for (const req of requests) {
  const format = req.mode || defaults.mode || "brackets";
  const fields = Object.entries(req.params).flatMap(entry => serialize(entry, format));
  const base = defaults.basePath + req.path;
  urls.push(fields.length ? [base, fields.join("&")].join("?") : base);
}
console.log(JSON.stringify({ urls }));
