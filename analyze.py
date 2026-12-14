"""
analyze.py  -  Steps 3-6 of the project: metrics, algorithms and findings.

Reads   data/graph/nodes.csv, data/graph/edges.csv   (made by collect_npm.py)
Writes  results/*.csv, results/summary.json, results/summary.md
        figures/*.png
        results/cytoscape_*.csv   (for drawing the core of the network)

Edge A -> B means "package A depends on package B".

Research questions (from the proposal)
  RQ1  Which packages are most critical by in-degree, PageRank and blast radius?
  RQ2  How much of the ecosystem breaks when top-ranked packages are removed,
       compared with random removal?
  RQ3  How much of the ecosystem depends on critical single-maintainer packages?

Our own implementations: weakly connected components (BFS), PageRank (power
iteration from the definition), blast radius (reverse BFS), removal/cascade
experiment, maintainer reach, power-law fit. NetworkX is only used to CHECK
our answers (and for strongly connected components).

Usage:
    pip install networkx numpy matplotlib
    python analyze.py
"""

import csv
import json
import math
import os
import random
from collections import Counter, deque

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
GRAPH = os.path.join(HERE, "data", "graph")
RESULTS = os.path.join(HERE, "results")
FIGURES = os.path.join(HERE, "figures")

ALPHA = 0.85            # PageRank damping factor (standard value)
TOP_K_REMOVE = 200      # how many packages the removal experiment removes
RANDOM_RUNS = 50        # random-removal repetitions to average over
TOP_CRITICAL = 100      # "critical" = top 100 by blast radius (as in proposal)
SEED = 6917

# Chart colours (validated categorical palette, light mode) and text inks.
C_BLUE, C_ORANGE, C_AQUA, C_YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
C_VIOLET = "#6250d6"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.axisbelow": True, "figure.dpi": 150, "savefig.dpi": 250,
    "savefig.bbox": "tight", "legend.frameon": False,
})


# ============================================================================
# Loading
# ============================================================================
def load():
    names, info = [], {}
    with open(os.path.join(GRAPH, "nodes.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            names.append(row["package"])
            maint = [m for m in row["maintainers"].split(";") if m]
            info[row["package"]] = {
                "downloads": int(float(row["weekly_downloads"] or 0)),
                "maintainers": maint,
                "n_maintainers": len(maint),
            }
    idx = {n: i for i, n in enumerate(names)}
    n = len(names)
    out_adj = [[] for _ in range(n)]   # i -> packages i depends on
    in_adj = [[] for _ in range(n)]    # i -> packages that depend on i
    seen = set()
    with open(os.path.join(GRAPH, "edges.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            a, b = row["source"], row["target"]
            if a in idx and b in idx and a != b and (a, b) not in seen:
                seen.add((a, b))
                out_adj[idx[a]].append(idx[b])
                in_adj[idx[b]].append(idx[a])
    return names, info, out_adj, in_adj


def to_networkx(n, out_adj):
    G = nx.DiGraph()
    G.add_nodes_from(range(n))
    G.add_edges_from((i, j) for i in range(n) for j in out_adj[i])
    return G


# ============================================================================
# Step 3/4: metrics and our own algorithms
# ============================================================================
def weak_components(n, out_adj, in_adj, removed=None):
    """Sizes of weakly connected components (BFS ignoring edge direction)."""
    removed = removed or set()
    seen = [False] * n
    sizes = []
    for s in range(n):
        if seen[s] or s in removed:
            continue
        seen[s] = True
        q, size = deque([s]), 0
        while q:
            u = q.popleft()
            size += 1
            for v in out_adj[u] + in_adj[u]:
                if not seen[v] and v not in removed:
                    seen[v] = True
                    q.append(v)
        sizes.append(size)
    return sorted(sizes, reverse=True)


def pagerank(n, out_adj, in_adj, alpha=ALPHA, tol=1e-12, max_iter=1000):
    """PageRank by power iteration, from the definition:
         x_i = (1 - alpha)/n + alpha * ( sum_{j -> i} x_j / k_out(j)
                                         + (sum of dangling x_j) / n )
    A package that depends on nothing (k_out = 0, 'dangling') shares its
    score equally with every node, so the scores always sum to 1."""
    out_deg = [len(a) for a in out_adj]
    dangling = [i for i in range(n) if out_deg[i] == 0]
    x = [1.0 / n] * n
    for it in range(1, max_iter + 1):
        d = alpha * sum(x[i] for i in dangling) / n
        new = [0.0] * n
        for i in range(n):
            s = 0.0
            for j in in_adj[i]:
                s += x[j] / out_deg[j]
            new[i] = (1 - alpha) / n + alpha * s + d
        err = sum(abs(new[i] - x[i]) for i in range(n))
        x = new
        if err < tol:
            return x, it
    return x, max_iter


def reach_from(start, in_adj, blocked=None):
    """Reverse BFS: every package that depends on `start` directly or
    indirectly (its 'blast radius' set). `start` itself is not included."""
    blocked = blocked or set()
    seen = {start}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in in_adj[u]:
            if v not in seen and v not in blocked:
                seen.add(v)
                q.append(v)
    seen.discard(start)
    return seen


def fit_power_law(values, min_tail=50):
    """Discrete power-law fit (Clauset, Shalizi & Newman 2009):
    alpha = 1 + n / sum(ln(k / (kmin - 0.5))), choosing kmin by the smallest
    Kolmogorov-Smirnov distance. Returns (alpha, kmin, n_tail, ks)."""
    vals = np.array([v for v in values if v > 0], dtype=float)
    best = None
    for kmin in sorted(set(vals)):
        tail = np.sort(vals[vals >= kmin])
        if len(tail) < min_tail:
            break
        a = 1 + len(tail) / np.sum(np.log(tail / (kmin - 0.5)))
        emp = np.arange(1, len(tail) + 1) / len(tail)
        fit = 1 - (tail / kmin) ** (1 - a)
        ks = float(np.max(np.abs(emp - fit)))
        if best is None or ks < best[3]:
            best = (float(a), int(kmin), int(len(tail)), ks)
    return best


def rank_vector(v):
    """Average ranks (ties share the mean rank), for Spearman correlation."""
    v = np.asarray(v, dtype=float)
    order = np.argsort(v)
    ranks = np.empty(len(v))
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0
        i = j + 1
    return ranks


def spearman(a, b):
    return float(np.corrcoef(rank_vector(a), rank_vector(b))[0, 1])


# ============================================================================
# RQ2: removal experiments
# ============================================================================
def cascade_curve(order, in_adj, n, k):
    """Remove packages in `order`. A removed package breaks itself and every
    package that depends on it (directly or indirectly). Returns the share of
    the network broken after 0..k removals."""
    broken = set()
    curve = [0.0]
    for node in order[:k]:
        if node not in broken:
            broken.add(node)
            broken |= reach_from(node, in_adj, blocked=broken)
        curve.append(len(broken) / n)
    return curve


def greedy_order(n, in_adj, k, reach_sets):
    """Worst-case attacker: each step removes the package that breaks the most
    NOT-yet-broken packages. Breaking is a coverage function, so a 'lazy'
    greedy (re-check only the current best candidate) gives the same answer
    as checking everyone each step, much faster."""
    import heapq
    heap = [(-(len(reach_sets[i]) + 1), i) for i in range(n)]
    heapq.heapify(heap)
    broken, order = set(), []
    while heap and len(order) < k:
        neg, i = heapq.heappop(heap)
        gain = len(({i} | reach_sets[i]) - broken)
        if not heap or gain >= -heap[0][0]:
            order.append(i)
            broken |= {i} | reach_sets[i]
        else:
            heapq.heappush(heap, (-gain, i))
    return order


# ============================================================================
# Figures
# ============================================================================
def ccdf(values):
    vals = np.sort(np.array([v for v in values if v > 0]))
    uniq = np.unique(vals)
    p = np.array([(vals >= u).mean() for u in uniq])
    return uniq, p


def fig_degree(in_deg, out_deg, fit_in):
    fig, ax = plt.subplots(figsize=(6, 4))
    for vals, col, lab in [(in_deg, C_BLUE, "In-degree (dependents)"),
                           (out_deg, C_ORANGE, "Out-degree (dependencies)")]:
        x, p = ccdf(vals)
        ax.loglog(x, p, "o", ms=4, color=col, label=lab, alpha=0.85)
    if fit_in:
        a, kmin, ntail, _ = fit_in
        frac = ntail / sum(1 for v in in_deg if v > 0)
        xs = np.logspace(math.log10(kmin), math.log10(max(in_deg)), 50)
        ax.loglog(xs, frac * (xs / kmin) ** (1 - a), "-", lw=2, color=INK2,
                  label=f"Power-law fit, α = {a:.2f} (k ≥ {kmin})")
    ax.set_xlabel("Degree k")
    ax.set_ylabel("P(K ≥ k)")
    ax.set_title("Degree distribution (complementary CDF)", loc="left")
    ax.legend()
    fig.savefig(os.path.join(FIGURES, "fig1_degree_ccdf.png"))
    plt.close(fig)


def fig_top_blast(top_rows, n):
    rows = top_rows[:15][::-1]
    fig, ax = plt.subplots(figsize=(7, 5))
    cols = [C_ORANGE if r["n_maintainers"] == 1 else C_BLUE for r in rows]
    y = np.arange(len(rows))
    ax.barh(y, [r["blast_radius"] for r in rows], color=cols, height=0.7,
            edgecolor="white", linewidth=1)
    ax.set_yticks(y, [r["package"] for r in rows])
    for yi, r in zip(y, rows):
        ax.text(r["blast_radius"], yi, f"  {100 * r['blast_radius'] / n:.1f}%",
                va="center", fontsize=8, color=INK2)
    ax.set_xlabel("Blast radius (packages that depend on it, directly or indirectly)")
    ax.set_title("Top 15 packages by blast radius", loc="left")
    ax.grid(axis="y", visible=False)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=C_ORANGE, label="1 maintainer"),
                       Patch(color=C_BLUE, label="2+ maintainers")],
              loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2)
    fig.savefig(os.path.join(FIGURES, "fig2_top_blast_radius.png"))
    plt.close(fig)


def fig_removal(curves, rand_mean, rand_std, k):
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    x = np.arange(k + 1)
    styles = [("Greedy (worst case)", C_VIOLET, "-"),
              ("Blast radius", C_BLUE, "-"),
              ("PageRank", C_AQUA, "--"),
              ("In-degree", C_YELLOW, ":")]
    for name, col, ls in styles:
        ax.plot(x, 100 * np.array(curves[name]), ls, lw=2, color=col, label=name)
    ax.plot(x, 100 * rand_mean, "-", lw=2, color=C_ORANGE, label="Random (mean)")
    ax.fill_between(x, 100 * (rand_mean - rand_std), 100 * (rand_mean + rand_std),
                    color=C_ORANGE, alpha=0.15, linewidth=0)
    ax.set_xlabel("Packages removed")
    ax.set_ylabel("Packages broken (% of network)")
    ax.set_title("Targeted vs random removal", loc="left")
    ax.legend(loc="best")
    ax.set_xlim(0, k)
    ax.set_ylim(bottom=0)
    fig.savefig(os.path.join(FIGURES, "fig3_removal_broken.png"))
    plt.close(fig)


def fig_albert(fracs, s_target, s_random):
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot(100 * fracs, s_target, "-o", ms=4, lw=2, color=C_BLUE,
            label="Targeted (highest total degree first)")
    ax.plot(100 * fracs, s_random, "-o", ms=4, lw=2, color=C_ORANGE,
            label="Random failure (mean)")
    ax.set_xlabel("Packages removed (% of network)")
    ax.set_ylabel("Largest weakly connected component\n(share of original nodes)")
    ax.set_title("Error and attack tolerance (Albert et al. 2000)", loc="left")
    ax.set_ylim(0, 1.02)
    ax.legend()
    fig.savefig(os.path.join(FIGURES, "fig4_albert_lwcc.png"))
    plt.close(fig)


def fig_maintainers(cover_curve, n):
    fig, ax = plt.subplots(figsize=(6, 4))
    x = np.arange(1, len(cover_curve) + 1)
    ax.plot(x, 100 * np.array(cover_curve) / n, "-", lw=2, color=C_BLUE)
    labelled = set()
    for target in (0.25, 0.5):
        hit = next((i + 1 for i, c in enumerate(cover_curve) if c / n >= target), None)
        if hit and hit not in labelled:
            labelled.add(hit)
            word = "account" if hit == 1 else "accounts"
            ax.plot([hit], [100 * cover_curve[hit - 1] / n], "o", ms=8,
                    color=C_BLUE, markeredgecolor="white", markeredgewidth=2)
            ax.annotate(f"{hit} {word} → {int(target * 100)}%+",
                        (hit, 100 * cover_curve[hit - 1] / n),
                        textcoords="offset points", xytext=(8, -14),
                        fontsize=9, color=INK2)
    ax.set_xlabel("Maintainer accounts compromised (worst case)")
    ax.set_ylabel("Packages affected (% of network)")
    ax.set_title("How few maintainers can reach the ecosystem?", loc="left")
    ax.set_ylim(bottom=0)
    fig.savefig(os.path.join(FIGURES, "fig5_maintainer_reach.png"))
    plt.close(fig)


def fig_popularity(downloads, blast):
    fig, ax = plt.subplots(figsize=(6, 4))
    d = np.array(downloads, dtype=float)
    b = np.array(blast, dtype=float)
    mask = d > 0
    ax.scatter(d[mask], b[mask] + 1, s=10, color=C_BLUE, alpha=0.35,
               edgecolors="none")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Weekly downloads")
    ax.set_ylabel("Blast radius + 1")
    ax.set_title("Weekly downloads vs blast radius", loc="left")
    fig.savefig(os.path.join(FIGURES, "fig6_downloads_vs_blast.png"))
    plt.close(fig)


# ============================================================================
# Main
# ============================================================================
def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main():
    os.makedirs(RESULTS, exist_ok=True)
    os.makedirs(FIGURES, exist_ok=True)
    random.seed(SEED)
    np.random.seed(SEED)

    names, info, out_adj, in_adj = load()
    n = len(names)
    m = sum(len(a) for a in out_adj)
    G = to_networkx(n, out_adj)
    S = {}

    # ---------------------------------------------------------------- basics
    print("Basic structure ...")
    in_deg = [len(a) for a in in_adj]
    out_deg = [len(a) for a in out_adj]
    wcc = weak_components(n, out_adj, in_adj)
    scc = sorted((len(c) for c in nx.strongly_connected_components(G)), reverse=True)
    assert wcc[0] == len(max(nx.weakly_connected_components(G), key=len)), \
        "our WCC disagrees with NetworkX"
    S["nodes"] = n
    S["edges"] = m
    S["density"] = m / (n * (n - 1))
    S["mean_degree_in_equals_out"] = m / n
    S["isolated_nodes"] = sum(1 for i in range(n) if in_deg[i] == 0 and out_deg[i] == 0)
    S["nodes_with_no_dependents"] = sum(1 for d in in_deg if d == 0)
    S["nodes_with_no_dependencies"] = sum(1 for d in out_deg if d == 0)
    S["max_in_degree"] = max(in_deg)
    S["max_out_degree"] = max(out_deg)
    S["n_weak_components"] = len(wcc)
    S["largest_wcc"] = wcc[0]
    S["largest_wcc_share"] = wcc[0] / n
    S["n_strong_components"] = len(scc)
    S["largest_scc"] = scc[0]
    S["nodes_in_cycles"] = sum(s for s in scc if s > 1)
    S["is_dag"] = nx.is_directed_acyclic_graph(G)
    und = G.to_undirected()
    S["avg_clustering_undirected"] = nx.average_clustering(und)
    S["reciprocity"] = nx.reciprocity(G) if m else 0.0
    fit_in = fit_power_law(in_deg)
    fit_out = fit_power_law(out_deg)
    S["powerlaw_in"] = dict(zip(["alpha", "kmin", "n_tail", "ks"], fit_in)) if fit_in else None
    S["powerlaw_out"] = dict(zip(["alpha", "kmin", "n_tail", "ks"], fit_out)) if fit_out else None
    fig_degree(in_deg, out_deg, fit_in)

    # --------------------------------------------------------------- PageRank
    print("PageRank (our implementation) ...")
    pr, iters = pagerank(n, out_adj, in_adj)
    pr_nx = nx.pagerank(G, alpha=ALPHA, tol=1e-12, max_iter=1000)
    diff = max(abs(pr[i] - pr_nx[i]) for i in range(n))
    top20 = sorted(range(n), key=lambda i: -pr[i])[:20]
    top20_nx = sorted(range(n), key=lambda i: -pr_nx[i])[:20]
    S["pagerank_iterations"] = iters
    S["pagerank_max_abs_diff_vs_networkx"] = diff
    S["pagerank_top20_same_as_networkx"] = top20 == top20_nx
    assert diff < 1e-8, "our PageRank disagrees with NetworkX"

    # ----------------------------------------------------------- blast radius
    print("Blast radius (reverse BFS from every package) ...")
    reach = [reach_from(i, in_adj) for i in range(n)]
    blast = [len(r) for r in reach]
    # check: blast radius = number of ancestors in NetworkX
    for i in random.sample(range(n), min(200, n)):
        assert blast[i] == len(nx.ancestors(G, i)), "blast radius check failed"
    S["blast_radius_checked_against_networkx_on"] = min(200, n)
    S["packages_with_blast_radius_0"] = sum(1 for b in blast if b == 0)
    S["mean_blast_radius"] = sum(blast) / n

    # ------------------------------------------------------------------ RQ1
    print("RQ1 rankings ...")
    rows = []
    rank_of = {}
    for metric, vals in [("in_degree", in_deg), ("pagerank", pr), ("blast_radius", blast)]:
        order = sorted(range(n), key=lambda i: (-vals[i], names[i]))
        rank_of[metric] = {i: r + 1 for r, i in enumerate(order)}
    for i in range(n):
        rows.append({
            "package": names[i], "in_degree": in_deg[i], "out_degree": out_deg[i],
            "pagerank": pr[i], "blast_radius": blast[i],
            "blast_radius_share": blast[i] / n,
            "rank_in_degree": rank_of["in_degree"][i],
            "rank_pagerank": rank_of["pagerank"][i],
            "rank_blast_radius": rank_of["blast_radius"][i],
            "weekly_downloads": info[names[i]]["downloads"],
            "n_maintainers": info[names[i]]["n_maintainers"],
            "maintainers": ";".join(info[names[i]]["maintainers"]),
        })
    rows.sort(key=lambda r: r["rank_blast_radius"])
    header = list(rows[0].keys())
    write_csv(os.path.join(RESULTS, "package_metrics.csv"), header,
              [[r[h] for h in header] for r in rows])

    def top_set(metric, k):
        return {i for i, r in rank_of[metric].items() if r <= k}
    S["top100_overlap"] = {
        "in_degree_vs_pagerank": len(top_set("in_degree", 100) & top_set("pagerank", 100)),
        "in_degree_vs_blast": len(top_set("in_degree", 100) & top_set("blast_radius", 100)),
        "pagerank_vs_blast": len(top_set("pagerank", 100) & top_set("blast_radius", 100)),
        "all_three": len(top_set("in_degree", 100) & top_set("pagerank", 100)
                         & top_set("blast_radius", 100)),
    }
    downloads = [info[x]["downloads"] for x in names]
    S["spearman"] = {
        "in_degree_vs_pagerank": spearman(in_deg, pr),
        "in_degree_vs_blast": spearman(in_deg, blast),
        "pagerank_vs_blast": spearman(pr, blast),
        "downloads_vs_blast": spearman(downloads, blast),
        "downloads_vs_in_degree": spearman(downloads, in_deg),
    }
    S["top10"] = {
        metric: [names[i] for i, r in sorted(rank_of[metric].items(), key=lambda t: t[1])[:10]]
        for metric in rank_of
    }
    S["top_blast"] = [{"package": r["package"], "blast_radius": r["blast_radius"],
                       "share": r["blast_radius_share"],
                       "n_maintainers": r["n_maintainers"]} for r in rows[:15]]
    fig_top_blast(rows, n)
    fig_popularity(downloads, blast)

    # ------------------------------------------------------------------ RQ2
    print("RQ2 removal experiments ...")
    k = min(TOP_K_REMOVE, n)
    orders = {
        "In-degree": sorted(range(n), key=lambda i: (-in_deg[i], names[i])),
        "PageRank": sorted(range(n), key=lambda i: (-pr[i], names[i])),
        "Blast radius": sorted(range(n), key=lambda i: (-blast[i], names[i])),
        "Greedy (worst case)": greedy_order(n, in_adj, k, reach),
    }
    curves = {name: cascade_curve(o, in_adj, n, k) for name, o in orders.items()}
    rand = []
    for _ in range(RANDOM_RUNS):
        o = list(range(n))
        random.shuffle(o)
        rand.append(cascade_curve(o, in_adj, n, k))
    rand = np.array(rand)
    rand_mean, rand_std = rand.mean(axis=0), rand.std(axis=0)
    fig_removal(curves, rand_mean, rand_std, k)
    checkpoints = [c for c in (1, 5, 10, 20, 50, 100, 200) if c <= k]
    removal_rows = []
    for c in checkpoints:
        row = [c] + [round(100 * curves[name][c], 2) for name in orders] + \
              [round(100 * rand_mean[c], 2), round(100 * rand_std[c], 2)]
        removal_rows.append(row)
    write_csv(os.path.join(RESULTS, "removal_broken_percent.csv"),
              ["removed"] + list(orders) + ["Random mean", "Random std"], removal_rows)
    S["removal_broken_percent"] = {
        str(c): {**{name: round(100 * curves[name][c], 2) for name in orders},
                 "Random mean": round(100 * float(rand_mean[c]), 2)}
        for c in checkpoints
    }
    S["greedy_first_10"] = [names[i] for i in orders["Greedy (worst case)"][:10]]

    # Albert et al.: largest weakly connected component under node removal
    total_deg = [in_deg[i] + out_deg[i] for i in range(n)]
    attack = sorted(range(n), key=lambda i: (-total_deg[i], names[i]))
    fracs = np.round(np.arange(0, 0.201, 0.01), 2)
    s_target, s_random = [], []
    rand_orders = []
    for _ in range(10):
        o = list(range(n))
        random.shuffle(o)
        rand_orders.append(o)
    for f in fracs:
        r = int(round(f * n))
        s_target.append(weak_components(n, out_adj, in_adj, set(attack[:r]))[0] / n)
        s_random.append(np.mean([weak_components(n, out_adj, in_adj, set(o[:r]))[0] / n
                                 for o in rand_orders]))
    fig_albert(fracs, s_target, s_random)
    write_csv(os.path.join(RESULTS, "albert_lwcc.csv"),
              ["fraction_removed", "lwcc_targeted", "lwcc_random_mean"],
              [[f, round(a, 4), round(b, 4)] for f, a, b in zip(fracs, s_target, s_random)])
    S["albert_lwcc"] = {str(f): {"targeted": round(a, 4), "random": round(float(b), 4)}
                        for f, a, b in zip(fracs, s_target, s_random) if f in (0.01, 0.05, 0.1, 0.2)}

    # ------------------------------------------------------------------ RQ3
    print("RQ3 maintainers ...")
    n_maint = [info[x]["n_maintainers"] for x in names]
    S["single_maintainer_share_all"] = sum(1 for c in n_maint if c == 1) / n
    S["no_maintainer_listed"] = sum(1 for c in n_maint if c == 0)
    by_blast = [i for i in sorted(range(n), key=lambda i: (-blast[i], names[i]))]
    rq3 = []
    for K in (10, 25, 50, 100, 250, 500):
        crit = by_blast[:K]
        single = [i for i in crit if n_maint[i] == 1]
        reached = set()
        for i in single:
            reached |= reach[i]
        reached_all = set()
        for i in crit:
            reached_all |= reach[i]
        rq3.append([K, len(single), round(100 * len(single) / K, 1),
                    len(reached), round(100 * len(reached) / n, 2),
                    round(100 * len(reached_all) / n, 2)])
    write_csv(os.path.join(RESULTS, "rq3_single_maintainer.csv"),
              ["top_k_by_blast", "single_maintainer_pkgs", "single_maintainer_pct",
               "packages_depending_on_them", "pct_of_network",
               "pct_reached_by_all_top_k"], rq3)
    S["rq3_single_maintainer"] = {str(r[0]): {"single": r[1], "single_pct": r[2],
                                              "reach_pct": r[4], "all_top_k_reach_pct": r[5]}
                                  for r in rq3}

    # maintainer-level reach: compromising one account affects every package
    # the account can publish, plus everything that depends on them
    maint_pkgs = {}
    for i, x in enumerate(names):
        for mt in info[x]["maintainers"]:
            maint_pkgs.setdefault(mt, []).append(i)
    maint_reach = {}
    for mt, pk in maint_pkgs.items():
        s = set(pk)
        for i in pk:
            s |= reach[i]
        maint_reach[mt] = s
    top_m = sorted(maint_reach, key=lambda mt: (-len(maint_reach[mt]), mt))
    write_csv(os.path.join(RESULTS, "maintainer_reach.csv"),
              ["maintainer", "packages_maintained", "packages_affected", "pct_of_network"],
              [[mt, len(maint_pkgs[mt]), len(maint_reach[mt]),
                round(100 * len(maint_reach[mt]) / n, 2)] for mt in top_m])
    S["n_maintainer_accounts"] = len(maint_pkgs)
    S["top_maintainer_reach_pct"] = [round(100 * len(maint_reach[mt]) / n, 2) for mt in top_m[:10]]
    # greedy cover: fewest accounts that together reach the most packages
    covered, cover_curve = set(), []
    import heapq
    heap = [(-len(maint_reach[mt]), mt) for mt in maint_reach]
    heapq.heapify(heap)
    while heap and len(cover_curve) < 200:
        neg, mt = heapq.heappop(heap)
        gain = len(maint_reach[mt] - covered)
        if not heap or gain >= -heap[0][0]:
            covered |= maint_reach[mt]
            cover_curve.append(len(covered))
        else:
            heapq.heappush(heap, (-gain, mt))
    S["accounts_to_reach"] = {
        f"{int(t * 100)}%": next((i + 1 for i, c in enumerate(cover_curve) if c / n >= t), None)
        for t in (0.1, 0.25, 0.5)
    }
    fig_maintainers(cover_curve, n)

    # -------------------------------------------------------------- Cytoscape
    core = set(by_blast[:150])
    write_csv(os.path.join(RESULTS, "cytoscape_core_edges.csv"),
              ["source", "target"],
              [[names[i], names[j]] for i in core for j in out_adj[i] if j in core])
    write_csv(os.path.join(RESULTS, "cytoscape_core_nodes.csv"),
              ["package", "blast_radius", "pagerank", "in_degree", "n_maintainers",
               "single_maintainer"],
              [[names[i], blast[i], pr[i], in_deg[i], n_maint[i],
                "yes" if n_maint[i] == 1 else "no"] for i in core])

    # ---------------------------------------------------------------- summary
    with open(os.path.join(RESULTS, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(S, f, indent=2)
    write_markdown(S)
    print("\nDone. See results/summary.md and the figures/ folder.")


def write_markdown(S):
    pct = lambda x: f"{100 * x:.1f}%"
    L = ["# Results summary", "",
         "## Network", "",
         f"- {S['nodes']:,} packages, {S['edges']:,} dependency edges "
         f"(mean {S['mean_degree_in_equals_out']:.2f} dependencies per package)",
         f"- Largest weakly connected component: {S['largest_wcc']:,} ({pct(S['largest_wcc_share'])})",
         f"- Largest strongly connected component: {S['largest_scc']} "
         f"({S['nodes_in_cycles']} packages sit in dependency cycles; DAG = {S['is_dag']})",
         f"- {S['nodes_with_no_dependents']:,} packages have no dependents in the sample; "
         f"{S['isolated_nodes']:,} are isolated",
         f"- Max in-degree {S['max_in_degree']}, max out-degree {S['max_out_degree']}",
         ]
    if S["powerlaw_in"]:
        L.append(f"- In-degree tail: power law α ≈ {S['powerlaw_in']['alpha']:.2f} "
                 f"for k ≥ {S['powerlaw_in']['kmin']} (KS = {S['powerlaw_in']['ks']:.3f})")
    L += ["", "## Checks", "",
          f"- PageRank: converged in {S['pagerank_iterations']} iterations; max difference "
          f"from NetworkX = {S['pagerank_max_abs_diff_vs_networkx']:.2e}; "
          f"same top 20 = {S['pagerank_top20_same_as_networkx']}",
          f"- Blast radius matched NetworkX ancestors on "
          f"{S['blast_radius_checked_against_networkx_on']} random packages", "",
          "## RQ1 - most critical packages", ""]
    for metric, top in S["top10"].items():
        L.append(f"- Top 10 by {metric}: {', '.join(top)}")
    o = S["top100_overlap"]
    sp = S["spearman"]
    L += [f"- Top-100 overlap: in-degree/PageRank {o['in_degree_vs_pagerank']}, "
          f"in-degree/blast {o['in_degree_vs_blast']}, PageRank/blast {o['pagerank_vs_blast']}, "
          f"all three {o['all_three']}",
          f"- Spearman: downloads vs blast radius {sp['downloads_vs_blast']:.2f}; "
          f"PageRank vs blast {sp['pagerank_vs_blast']:.2f}", "",
          "| Package | Blast radius | Share | Maintainers |", "|---|---|---|---|"]
    for r in S["top_blast"][:10]:
        L.append(f"| {r['package']} | {r['blast_radius']} | {pct(r['share'])} | {r['n_maintainers']} |")
    L += ["", "## RQ2 - removal (packages broken, % of network)", "",
          "| Removed | " + " | ".join(next(iter(S["removal_broken_percent"].values())).keys()) + " |",
          "|---" * (1 + len(next(iter(S["removal_broken_percent"].values())))) + "|"]
    for c, v in S["removal_broken_percent"].items():
        L.append(f"| {c} | " + " | ".join(f"{x}%" for x in v.values()) + " |")
    L += ["", "Largest WCC (Albert et al. style):", ""]
    for f, v in S["albert_lwcc"].items():
        L.append(f"- {float(f) * 100:.0f}% removed: targeted {v['targeted']:.3f}, random {v['random']:.3f}")
    L += ["", "## RQ3 - single maintainers", "",
          f"- {pct(S['single_maintainer_share_all'])} of all packages have one maintainer "
          f"({S['no_maintainer_listed']} list none)"]
    for K, v in S["rq3_single_maintainer"].items():
        L.append(f"- Top {K} by blast radius: {v['single']} single-maintainer "
                 f"({v['single_pct']}%), reaching {v['reach_pct']}% of the network "
                 f"(all top {K}: {v['all_top_k_reach_pct']}%)")
    L.append(f"- {S['n_maintainer_accounts']:,} maintainer accounts; fewest accounts needed "
             f"to reach 10% / 25% / 50% of packages: "
             + " / ".join(str(v) for v in S["accounts_to_reach"].values()))
    with open(os.path.join(RESULTS, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
