import posixpath
import re


def rebase(url, prefix):
    if re.match(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|[/#?])", url):
        return url
    path = re.split("[?#]", url, 1)[0]
    target = posixpath.normpath(posixpath.join(prefix, path))
    if path.endswith("/"):
        target += "/"
    return target + url[len(path):]
