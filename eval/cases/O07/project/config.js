function configure(defaults, request) {
  return {
    path: defaults.basePath + request.path,
    params: request.params
  };
}

module.exports = configure;
