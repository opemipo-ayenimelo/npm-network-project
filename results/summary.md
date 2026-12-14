# Results summary

## Network

- 5,000 packages, 8,429 dependency edges (mean 1.69 dependencies per package)
- Largest weakly connected component: 3,693 (73.9%)
- Largest strongly connected component: 3 (10 packages sit in dependency cycles; DAG = False)
- 2,131 packages have no dependents in the sample; 982 are isolated
- Max in-degree 292, max out-degree 70
- In-degree tail: power law α ≈ 2.55 for k ≥ 16 (KS = 0.068)

## Checks

- PageRank: converged in 24 iterations; max difference from NetworkX = 9.94e-11; same top 20 = True
- Blast radius matched NetworkX ancestors on 200 random packages

## RQ1 - most critical packages

- Top 10 by in_degree: tslib, @babel/helper-plugin-utils, @types/node, debug, @babel/runtime, semver, @aws-sdk/types, @smithy/types, @aws-sdk/core, chalk
- Top 10 by pagerank: tslib, @types/node, @babel/helper-plugin-utils, undici-types, @types/unist, @babel/runtime, @babel/types, debug, @smithy/types, es-errors
- Top 10 by blast_radius: tslib, debug, @babel/helper-validator-identifier, picomatch, @babel/helper-string-parser, @babel/types, js-tokens, undici-types, @types/node, picocolors
- Top-100 overlap: in-degree/PageRank 68, in-degree/blast 49, PageRank/blast 60, all three 44
- Spearman: downloads vs blast radius 0.55; PageRank vs blast 0.92

| Package | Blast radius | Share | Maintainers |
|---|---|---|---|
| tslib | 334 | 6.7% | 7 |
| debug | 217 | 4.3% | 2 |
| @babel/helper-validator-identifier | 198 | 4.0% | 4 |
| picomatch | 198 | 4.0% | 4 |
| @babel/helper-string-parser | 172 | 3.4% | 4 |
| @babel/types | 171 | 3.4% | 4 |
| js-tokens | 171 | 3.4% | 1 |
| undici-types | 170 | 3.4% | 2 |
| @types/node | 165 | 3.3% | 1 |
| picocolors | 157 | 3.1% | 1 |

## RQ2 - removal (packages broken, % of network)

| Removed | In-degree | PageRank | Blast radius | Greedy (worst case) | Random mean |
|---|---|---|---|---|---|
| 1 | 6.7% | 6.7% | 6.7% | 6.7% | 0.1% |
| 5 | 17.16% | 14.58% | 15.26% | 17.82% | 0.65% |
| 10 | 19.28% | 22.22% | 19.34% | 24.96% | 1.19% |
| 20 | 26.64% | 27.48% | 23.9% | 32.18% | 2.3% |
| 50 | 33.44% | 35.76% | 31.12% | 41.1% | 5.1% |
| 100 | 39.76% | 41.4% | 36.78% | 46.92% | 9.36% |
| 200 | 43.92% | 46.48% | 40.68% | 53.36% | 16.06% |

Largest WCC (Albert et al. style):

- 1% removed: targeted 0.639, random 0.728
- 5% removed: targeted 0.452, random 0.686
- 10% removed: targeted 0.136, random 0.633
- 20% removed: targeted 0.004, random 0.531

## RQ3 - single maintainers

- 48.9% of all packages have one maintainer (16 list none)
- Top 10 by blast radius: 3 single-maintainer (30.0%), reaching 7.86% of the network (all top 10: 19.18%)
- Top 25 by blast radius: 8 single-maintainer (32.0%), reaching 12.52% of the network (all top 25: 25.62%)
- Top 50 by blast radius: 29 single-maintainer (58.0%), reaching 18.54% of the network (all top 50: 30.5%)
- Top 100 by blast radius: 53 single-maintainer (53.0%), reaching 24.64% of the network (all top 100: 35.6%)
- Top 250 by blast radius: 120 single-maintainer (48.0%), reaching 27.34% of the network (all top 250: 39.42%)
- Top 500 by blast radius: 246 single-maintainer (49.2%), reaching 31.6% of the network (all top 500: 45.1%)
- 3,833 maintainer accounts; fewest accounts needed to reach 10% / 25% / 50% of packages: 1 / 3 / 13
