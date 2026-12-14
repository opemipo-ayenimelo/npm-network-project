# Single Points of Failure in the npm Dependency Network

**Which few packages and maintainers could break a large part of the JavaScript ecosystem?**

I built a network of the **5,000 most-downloaded npm packages** and used network science
(PageRank, blast radius and removal experiments) to find npm's single points of failure.

*Course project for COMP 6917 Complex Networks, Fall 2026.*

---

## The question

Modern JavaScript apps install hundreds of packages, and most of those packages depend on
other packages. If one widely used package breaks, is deleted or is hijacked, everything that
depends on it, directly or indirectly, can be affected. This happened in practice with `left-pad` (2016)
and `event-stream` (2018).

This project asks:

1. **Which packages are the most critical?** Which ones does the most of npm depend on?
2. **How fragile is the network?** What happens if a few key packages are removed, compared with random ones?
3. **Who maintains the critical packages?** How many of them rely on a single person, and how
   few maintainer accounts would an attacker need to reach a large part of npm?

## Key results

| Finding | Result |
|---|---|
| Most critical package | **`tslib`** is depended on (directly or indirectly) by **6.7%** of the network |
| Targeted vs random removal | Removing **10 key packages breaks about 25%** of npm, vs **about 1%** for 10 random ones |
| Single maintainers | **Over half** of the 100 most critical packages have a **single maintainer** |
| Maintainer concentration | Only **13 maintainer accounts** reach **half the network** |

In short, npm works fine if you break random packages, but it is very fragile when the *right*
few packages or people are hit.

![Targeted vs random removal: removing the most critical packages breaks far more of npm than removing random ones](figures/fig3_removal_broken.png)

*Each line shows how much of npm breaks as more packages are removed. Removing packages chosen
by importance (top lines) breaks far more than removing random packages (bottom line).*

![How few maintainer accounts can reach the ecosystem: 3 accounts reach 25%, 13 accounts reach 50%](figures/fig5_maintainer_reach.png)

*If a small number of maintainer accounts were compromised, a large share of npm would be affected.*

## Method in simple words

1. **Collect the data** (`collect_npm.py`). Using npm's public APIs, find popular packages, rank
   them by weekly downloads and keep the top 5,000. For each one, record which packages it
   depends on and who maintains it.
2. **Build the network.** Each package is a node. An arrow from **A to B** means **A depends on B**.
   Only runtime dependencies count, because those are what users actually install.
3. **Measure importance** (`analyze.py`) in three ways:
   - **In-degree**: how many packages depend on it directly
   - **PageRank**: importance that flows down dependency chains (the same idea Google used to rank web pages)
   - **Blast radius**: how many packages depend on it *directly or indirectly*, meaning everything that
     would break if it disappeared
4. **Removal experiments.** Remove the most important packages one by one and count how much of the
   network breaks. Compare this with removing random packages (averaged over 50 runs).
5. **Maintainer analysis.** Check how many critical packages have only one maintainer, and find the
   smallest set of maintainer accounts that together reach 10%, 25% and 50% of the network.

I wrote PageRank, blast radius and the removal experiments myself, and checked them against the
NetworkX library. My PageRank matched NetworkX to within 1e-10.

## Project structure

```
collect_npm.py     Step 1: download the data from npm (standard library only)
analyze.py         Step 2: all metrics, experiments and charts
data/raw/          raw data collected from npm
data/graph/        the network: nodes.csv (packages) and edges.csv (dependencies)
results/           computed results; summary.md has every headline number
figures/           charts (PNG)
report/            full written report (report.pdf) and its LaTeX source
```

## How to run it

You need Python 3.10 or newer.

```bash
# 1. Install the libraries
pip install -r requirements.txt

# 2. (Optional) Re-collect the data from npm. Takes about 10–20 minutes and needs internet.
#    The data used in the report is already included, so you can skip this.
python collect_npm.py

# 3. Run the analysis. Takes about 1 minute and writes results/ and figures/
python analyze.py
```

If `collect_npm.py` stops part-way, run it again and it carries on where it left off.

Note: re-collecting the data downloads npm as it is *today*, so the numbers may differ slightly
from the results above, which were collected on 17 November 2026.

## Limitations

- Blast radius only counts dependents inside the 5,000-package sample, so real-world reach is larger.
- Maintainer counts are npm publishing rights, not all contributors on GitHub.
- Only each package's latest version is used. Real installs resolve version ranges.
- A central package isn't automatically risky. These results measure *exposure*, not how likely an attack is.

## Tools

Python · NetworkX · NumPy · SciPy · Matplotlib · npm registry API · Cytoscape (for network visuals)

## Full report

See [`report/report.pdf`](report/report.pdf) for the full write-up.
