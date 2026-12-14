"""
collect_npm.py  -  Step 1 of the project: build the npm dependency network.

What it does
  1. Finds candidate packages with the npm registry search API (many broad
     search terms, so we get a large pool of well-known packages).
  2. Ranks the candidates by weekly downloads and keeps the TOP_N most popular.
  3. For each kept package, downloads the manifest of its latest version and
     records its runtime dependencies ("dependencies" only - devDependencies
     are not installed by people who use the package) and its maintainers.
  4. Writes the graph: an edge A -> B means "A depends on B".

Only the Python standard library is used, so there is nothing to install.

Usage (from inside the project folder):
    python collect_npm.py

The script saves its progress. If it stops (internet drops, laptop sleeps),
just run it again and it continues where it left off.
"""

import csv
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

TOP_N = 5000
PAGES_PER_TERM = 4          # 4 pages x 250 results = up to 1,000 per term
WORKERS = 12                # parallel downloads (be polite to the registry)

REGISTRY = "https://registry.npmjs.org"
DOWNLOADS_API = "https://api.npmjs.org/downloads/point/last-week"

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "data", "raw")
GRAPH = os.path.join(HERE, "data", "graph")

# Broad search terms covering most areas of the JavaScript ecosystem.
SEARCH_TERMS = [
    "javascript", "typescript", "node", "react", "vue", "angular", "svelte",
    "webpack", "babel", "eslint", "rollup", "vite", "esbuild", "postcss",
    "css", "html", "http", "server", "express", "api", "cli", "util", "utils",
    "string", "array", "object", "promise", "async", "stream", "file", "fs",
    "path", "json", "parser", "ast", "date", "time", "color", "log", "debug",
    "test", "jest", "mocha", "types", "polyfill", "es6", "buffer", "crypto",
    "hash", "url", "regex", "glob", "config", "env", "aws", "google", "azure",
    "plugin", "loader", "build", "compiler", "lint", "format", "math",
    "number", "event", "emitter", "browser", "dom", "ui", "component",
    "database", "sql", "mongodb", "redis", "graphql", "websocket", "auth",
    "jwt", "image", "svg", "markdown", "template", "cache", "queue", "react-native",
    "next", "nestjs", "prettier", "terminal", "chalk", "process", "os",
]


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
def get_json(url, retries=6):
    """GET a URL and return parsed JSON, or None if it does not exist.
    Retries with a growing wait when the server is busy (HTTP 429/5xx)."""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "comp6917-course-project (student research)",
                "Accept": "application/json",
            })
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429 or e.code >= 500:
                time.sleep(2 ** attempt + random.random())
                continue
            return None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            time.sleep(2 ** attempt + random.random())
        except json.JSONDecodeError:
            return None
    return None


def encode_name(name):
    """Scoped names like @babel/core must be sent as @babel%2Fcore."""
    return urllib.parse.quote(name, safe="@")


def progress(done, total, label):
    sys.stdout.write(f"\r  {label}: {done}/{total}")
    sys.stdout.flush()
    if done == total:
        sys.stdout.write("\n")


# ----------------------------------------------------------------------------
# Step 1: candidate packages from the search API
# ----------------------------------------------------------------------------
def search_candidates():
    path = os.path.join(RAW, "candidates.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    print("Step 1/3: searching the registry for candidate packages ...")
    candidates = {}   # name -> weekly downloads (None if search did not say)
    for i, term in enumerate(SEARCH_TERMS, 1):
        for page in range(PAGES_PER_TERM):
            query = urllib.parse.urlencode({
                "text": term, "size": 250, "from": page * 250,
                "popularity": 1.0, "quality": 0.0, "maintenance": 0.0,
            })
            data = get_json(f"{REGISTRY}/-/v1/search?{query}")
            objects = (data or {}).get("objects") or []
            for obj in objects:
                name = obj.get("package", {}).get("name")
                if not name:
                    continue
                weekly = (obj.get("downloads") or {}).get("weekly")
                if name not in candidates or candidates[name] is None:
                    candidates[name] = weekly
            if len(objects) < 250:
                break
            time.sleep(0.2)
        progress(i, len(SEARCH_TERMS), "search terms")

    with open(path, "w", encoding="utf-8") as f:
        json.dump(candidates, f)
    print(f"  found {len(candidates):,} candidate packages")
    return candidates


# ----------------------------------------------------------------------------
# Step 2: weekly downloads for candidates the search did not give a number for
# ----------------------------------------------------------------------------
def fill_downloads(candidates):
    missing = [n for n, d in candidates.items() if d is None]
    if not missing:
        return candidates
    print(f"Step 2/3: getting weekly downloads for {len(missing):,} packages ...")

    unscoped = [n for n in missing if not n.startswith("@")]
    scoped = [n for n in missing if n.startswith("@")]

    # The downloads API accepts up to 128 unscoped names in one request.
    batches = [unscoped[i:i + 128] for i in range(0, len(unscoped), 128)]
    for i, batch in enumerate(batches, 1):
        data = get_json(f"{DOWNLOADS_API}/{','.join(batch)}") or {}
        for name in batch:
            entry = data.get(name)
            candidates[name] = entry.get("downloads", 0) if entry else 0
        progress(i, len(batches), "download batches")

    # Scoped names have to be asked one at a time.
    def one(name):
        data = get_json(f"{DOWNLOADS_API}/{name}")
        return name, (data or {}).get("downloads", 0)

    if scoped:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(one, n) for n in scoped]
            for i, fut in enumerate(as_completed(futures), 1):
                name, dl = fut.result()
                candidates[name] = dl
                progress(i, len(scoped), "scoped packages")

    with open(os.path.join(RAW, "candidates.json"), "w", encoding="utf-8") as f:
        json.dump(candidates, f)
    return candidates


# ----------------------------------------------------------------------------
# Step 3: latest manifest (dependencies + maintainers) for the top packages
# ----------------------------------------------------------------------------
def fetch_manifest(name):
    """Return the manifest of the latest version of a package, or None."""
    data = get_json(f"{REGISTRY}/{encode_name(name)}/latest")
    if data and "version" in data:
        return data
    # Fallback: download the full package document and pick the latest version.
    doc = get_json(f"{REGISTRY}/{encode_name(name)}")
    if not doc:
        return None
    latest = (doc.get("dist-tags") or {}).get("latest")
    manifest = (doc.get("versions") or {}).get(latest)
    if manifest and not manifest.get("maintainers"):
        manifest["maintainers"] = doc.get("maintainers") or []
    return manifest


def slim(name, manifest):
    """Keep only the fields the project needs (this is our raw data)."""
    deps = manifest.get("dependencies") or {}
    if not isinstance(deps, dict):
        deps = {}
    maintainers = []
    for m in manifest.get("maintainers") or []:
        if isinstance(m, dict) and m.get("name"):
            maintainers.append(m["name"])
        elif isinstance(m, str):
            maintainers.append(m.split("<")[0].strip())
    return {
        "name": name,
        "version": manifest.get("version"),
        "dependencies": sorted(deps.keys()),
        "maintainers": sorted(set(maintainers)),
    }


def fetch_manifests(top_names):
    path = os.path.join(RAW, "manifests.jsonl")
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    done[rec["name"]] = rec
    todo = [n for n in top_names if n not in done]
    print(f"Step 3/3: downloading manifests ({len(done):,} already saved, "
          f"{len(todo):,} to go) ...")

    failed = []
    with open(path, "a", encoding="utf-8") as out, \
            ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(fetch_manifest, n): n for n in todo}
        for i, fut in enumerate(as_completed(futures), 1):
            name = futures[fut]
            manifest = fut.result()
            if manifest is None:
                failed.append(name)
            else:
                rec = slim(name, manifest)
                done[name] = rec
                out.write(json.dumps(rec) + "\n")
                out.flush()
            progress(i, len(todo), "manifests")
    if failed:
        print(f"  could not download {len(failed)} packages "
              f"(run the script again to retry them)")
    return done


# ----------------------------------------------------------------------------
# Build the graph files
# ----------------------------------------------------------------------------
def write_graph(top_names, downloads, manifests):
    nodes = [n for n in top_names if n in manifests]
    node_set = set(nodes)

    edges = []
    outside = 0
    for n in nodes:
        for dep in manifests[n]["dependencies"]:
            if dep == n:
                continue
            if dep in node_set:
                edges.append((n, dep))
            else:
                outside += 1

    with open(os.path.join(GRAPH, "nodes.csv"), "w", newline="",
              encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["package", "version", "weekly_downloads", "n_maintainers",
                    "maintainers", "n_runtime_deps"])
        for n in nodes:
            m = manifests[n]
            w.writerow([n, m["version"], downloads.get(n, 0),
                        len(m["maintainers"]), ";".join(m["maintainers"]),
                        len(m["dependencies"])])

    with open(os.path.join(GRAPH, "edges.csv"), "w", newline="",
              encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source", "target"])   # source depends on target
        w.writerows(edges)

    info = {
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "top_n_requested": TOP_N,
        "nodes": len(nodes),
        "edges": len(edges),
        "dependencies_pointing_outside_sample": outside,
        "search_terms": SEARCH_TERMS,
        "edge_meaning": "source depends on target (runtime dependencies only)",
    }
    with open(os.path.join(RAW, "collection_info.json"), "w",
              encoding="utf-8") as f:
        json.dump(info, f, indent=2)
    return info


def main():
    os.makedirs(RAW, exist_ok=True)
    os.makedirs(GRAPH, exist_ok=True)
    start = time.time()

    candidates = search_candidates()
    if not candidates:
        sys.exit("No packages found - check your internet connection and try again.")
    candidates = fill_downloads(candidates)

    ranked = sorted(candidates, key=lambda n: candidates[n] or 0, reverse=True)
    top_names = ranked[:TOP_N]
    with open(os.path.join(RAW, "top_packages.csv"), "w", newline="",
              encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rank", "package", "weekly_downloads"])
        for i, n in enumerate(top_names, 1):
            w.writerow([i, n, candidates[n] or 0])

    manifests = fetch_manifests(top_names)
    info = write_graph(top_names, candidates, manifests)

    mins = (time.time() - start) / 60
    print("\nDone in {:.1f} minutes.".format(mins))
    print(f"  nodes: {info['nodes']:,}   edges: {info['edges']:,}")
    print(f"  files written to: {GRAPH}")


if __name__ == "__main__":
    main()
