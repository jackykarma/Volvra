function encode(params) {
  const parts = [];
  for (const [key, value] of Object.entries(params)) {
    if (typeof value === "object") {
      for (const [name, item] of Object.entries(value)) {
        parts.push(key + "[" + name + "]=" + encodeURIComponent(item));
      }
    } else {
      parts.push(key + "=" + encodeURIComponent(value));
    }
  }
  return parts.join("&");
}

module.exports = encode;
