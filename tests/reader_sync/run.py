"""Compare the shared timing core and both readers' visible highlights."""
import argparse
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
from urllib.parse import urlsplit


HERE = Path(__file__).resolve().parent
SERVER = HERE.parents[1]
FIELDS = ("word", "phrase", "words", "text")


def original_xhtml(sentences):
    paragraphs = []
    for sentence in sentences:
        words = "".join(
            '<span epub:type="storyteller:word-span" id="{}">{}</span>{}'.format(
                escape(word["id"]), escape(word["text"]), escape(word["after"])
            ) for word in sentence["words"]
        )
        paragraphs.append('<p><span epub:type="storyteller:sentence-span" id="{}">{}</span></p>'.format(
            escape(sentence["id"]), words))
    return ('<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            'lang="de"><head><title>Test</title></head><body>' + "".join(paragraphs) + "</body></html>")


def android_playback_samples(project, args, output):
    gradle = args.gradle or shutil.which("gradle")
    if not gradle:
        raise RuntimeError("Gradle 8.14 is required. Set --gradle to the executable.")
    cmd = [gradle, "-p", str(project)]
    if args.gradle_cache:
        cmd += ["--project-cache-dir", str(args.gradle_cache.resolve())]
    cmd += [":app:testDebugUnitTest", "--tests", "*.ReaderSyncContractTest", "--rerun"]
    subprocess.run(cmd, check=True, env={**os.environ, "AUDILEGE_SYNC_MARKS": str(output)})
    return json.loads(output.read_text(encoding="utf-8"))


class FixtureHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, resources, result, **kwargs):
        self.resources = resources
        self.result = result
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        entry = self.resources.get(path)
        if entry is None:
            self.send_error(404)
            return
        content_type, body = entry
        data = body.read_bytes() if isinstance(body, Path) else body
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        origin = "http://127.0.0.1:" + str(self.server.server_port)
        if self.path != "/results":
            # The real web UI can send a progress beacon as the browser shuts down.
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.headers.get("Origin") != origin:
            self.send_error(403)
            return
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 1024 * 1024:
            self.send_error(400)
            return
        self.result.update(json.loads(self.rfile.read(size)))
        self.send_response(204)
        self.end_headers()

    def log_message(self, fmt, *args):
        pass


def browser_observations(project, binary, inputs, profile):
    # Import the exact production bundle order; start no application, DB or media service.
    sys.path.insert(0, str(SERVER))
    from server import browser_bundle
    resources = {
        "/": ("text/html", HERE / "compare.html"),
        "/inputs": ("application/json", json.dumps(inputs).encode()),
        "/web/web/audilege-ui.js": ("text/javascript", browser_bundle()),
    }
    files = [("/web/tests/", SERVER / "tests", ("reader-sync.html", "reader-sync-observer.js")),
             ("/web/web/", SERVER / "web", ("index.html", "*.css", "*.webp", "favicon.ico")),
             ("/android/app/src/test/js/", project / "app/src/test/js", ("reader-sync.html",)),
             ("/android/app/src/main/assets/", project / "app/src/main/assets", ("reader-sync-core.js", "reader-highlight.js"))]
    for prefix, directory, patterns in files:
        for pattern in patterns:
            for path in directory.glob(pattern):
                mime = "text/javascript" if path.suffix == ".js" else mimetypes.guess_type(path.name)[0]
                resources[prefix + path.name] = (mime, path)
    result = {}
    handler = partial(FixtureHandler, resources=resources, result=result)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as http:
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run([binary, "--headless=new", "--dump-dom", "--virtual-time-budget=12000",
                            "--disable-background-networking", "--no-first-run", "--disable-extensions",
                            "--user-data-dir=" + str(profile), f"http://127.0.0.1:{http.server_port}/"],
                           check=True, stdout=subprocess.DEVNULL, timeout=90)
        finally:
            http.shutdown()
            worker.join()
    if "observations" not in result:
        raise RuntimeError(result.get("error", "Browser did not return observations."))
    return result["observations"]


def compare(cases, observed):
    passed = failures = 0
    for case in cases:
        case_id = case["id"]
        for platform in ("android", "web"):
            rows = observed[case_id][platform]
            if len(rows) != len(case["checks"]):
                raise ValueError(f"{platform}/{case_id}: incomplete observations")
            for check, actual in zip(case["checks"], rows):
                key = f"{case_id}/{check['from']}/{check['at']}"
                wanted = {k: check[k] for k in FIELDS}
                if actual == wanted:
                    passed += 1
                    continue
                changes = {k: actual[k] for k in FIELDS if actual[k] != wanted[k]}
                failures += 1
                print(f"FAIL {platform} {key}: {changes} (expected { {k: wanted[k] for k in changes} })")
    print(f"{passed} passed, {failures} failed.")
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--android", type=Path, default=SERVER.parent / "android/audilege")
    parser.add_argument("--gradle", help="Path to Gradle 8.14")
    parser.add_argument("--gradle-cache", type=Path, help="Optional Gradle project cache directory")
    parser.add_argument("--browser", help="Path to installed Edge, Chrome or Chromium")
    args = parser.parse_args()
    project = args.android.resolve()
    canonical = project / "app/src/main/assets/reader-sync-core.js"
    if canonical.read_bytes() != (SERVER / "web/reader-sync-core.js").read_bytes():
        parser.exit(1, "The server copy of reader-sync-core.js differs from the canonical Android asset.\n")
    binary = args.browser or next((p for name in ("chromium", "google-chrome", "msedge")
                                    if (p := shutil.which(name))), None)
    if not binary:
        parser.error("Pass --browser with the path to a Chromium browser.")
    fixture = json.loads((project / "app/src/test/resources/reader-sync.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="audilege-sync-") as tmp:
        samples = android_playback_samples(project, args, Path(tmp) / "playback.json")
        inputs = []
        for case in fixture["cases"]:
            # Keep expectations outside the browser adapters.
            scenario = {**case, "checks": [{k: check[k] for k in ("at", "from")} for check in case["checks"]]}
            inputs.append(dict(scenario=scenario, xhtml=original_xhtml(case["sentences"]), playback=samples[case["id"]]))
        observed = browser_observations(project, binary, inputs, Path(tmp) / "browser")
    return compare(fixture["cases"], observed)


if __name__ == "__main__":
    sys.exit(main())
