```libera-macro
% !table-widths = [[178], [211, 265]]
```

# Automatic Approach Procedure Design with Reinforcement Learning

# 1. Why Naive RL Produces "Spaghetti" Instead of an Approach Chart

If you drop aircraft at TMA entry fixes and optimize `Safety - Fuel` with free-form edit tokens, RL will **not** invent a Point Merge arc or a trombone. Under light traffic, it will fly straight lines to the FAF; under heavy traffic, it will generate bespoke, tangled "spaghetti" where every aircraft weaves through whatever gap exists that minute.

Real approach charts (STARs, trombones, Point Merge) are **not** optimal for a single isolated scenario. They emerge as a compromise under four specific pressures—and if your RL environment omits them, no chart-like structure will appear:

- **Congestion beyond runway capacity:** Delay-absorption geometry only has a reason to exist when arrival waves temporarily exceed FAF throughput (e.g., clustered spawns with mixed wake categories and speeds). Without transient overload, pure speed control + direct-to wins every time.
- **A strict FAF stabilization gate:** Aircraft cannot enter the FAF from arbitrary headings or excess energy. Enforcing a stabilized final segment (e.g., established on the final approach course $\ge 3\text{–}5\text{ NM}$ before the FAF, intercept angle $\le 30^\circ$, within a tight altitude/CAS gate) immediately eliminates chaotic last-second maneuvers near the runway.
- **Instruction simplicity (information bottleneck):** The real magic of a trombone or a Point Merge arc is *maximum delay flexibility per controller instruction*. Heavily penalizing the number of edit tokens per aircraft (just like the $N_{\text{clr}}$ workload penalty in your EMS formulation) prevents micro-wiggles and forces the policy to discover single-turn or two-turn geometric motifs that absorb 1–5 minutes of delay cleanly.
- **Spatial regularity (what makes a flow a *chart*):** An approach chart is a **low-entropy shared manifold**—flights arriving from the same entry fix follow roughly the same corridor across different days, making traffic predictable and leaving predictable airspace free for departures, terrain, or noise zones. Without either departure keep-out zones or a **spatial dispersion penalty** across episodes, there is zero incentive for Tuesday's trajectories to align with Monday's.

# 2. Adapting Your Edit Token for Chart-Neutral Emergence

1. **Anchor everything in the FAF/runway frame.** Put the FAF at $(0,0)$ and align the extended final approach course along $-x$. Every approach chart in the world is fundamentally organized around this axis, so working in the FAF frame gives you universal geometric invariance without absolute lat/lon.
2. **Use 3 minimal, neutral Euclidean primitives (capped at 2–3 per aircraft):**
   - `VECTOR(t_start, delta_hdg, dist)` — straight leg (lets dog-legs, downwind extensions, and trombones emerge).
   - `ARC(t_start, turn_radius, sweep_angle)` — constant-radius turn (lets Point Merge arcs and curved RNP-AR paths emerge without ever naming "PMS").
   - `SPEED(t_start, cas)` — separates timing control from lateral geometry.
3. **Replace `<end_coordinate>` + free final ray with a deterministic stabilized join.** Every edit chain ends by automatically joining the extended final approach axis via a bounded intercept (e.g., choosing only the upstream intercept distance $s_{\text{join}}$ or a course-relative intercept angle $\in \{20^\circ, 30^\circ, 45^\circ\}$). This keeps the geometry 100% chart-neutral while guaranteeing zero divergent rays, zero off-route coordinates, and 100% compilability into Strangetide's `VM`/`FM`, `RF`/`AF`, and `TF` legs.

Notice what happens here: the RL agent has no concept of "trombone" or "Point Merge," yet both structures are compact 1-to-2-token expressions in this exact grammar—alongside potentially novel geometries humans haven't named.

The simulated example below illustrates how a 3-token sequence (`SPEED`, `VECTOR`, `ARC`) plus a deterministic stabilized join ($s_{\text{join}} = 7.61\text{ NM}$, $30^\circ$ intercept) compiles into a flyable arrival path in the FAF frame:

![Simulated vectored arrival path in the FAF frame and its corresponding 3-token RL edit sequence compiled into Strangetide TF, VM, and RF legs](_assets/1118_strangetide/1128_Automated_Procedure_Design.md/py-token-sequence-sample-path.1.6d9ea07932.png)

# 3. Two Concrete Formulations for "Chart Emergence"

Depending on how literally you mean "chart," there are two clean ways to run this experiment so the output is genuinely interpretable rather than noise 


|                                                                                                      |                                                                                                                                                                                                                                                                                                                            |                                                                                                                                                                                                                                                                                             |                                                                                                                                                   |
| ---------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Approach**                                                                                         | **How It Works**                                                                                                                                                                                                                                                                                                           | **What Emerges**                                                                                                                                                                                                                                                                            | **Best For**                                                                                                                                      |
| <span data-line-height="1.15">[color=#1f1f1f]**A. Emergent Flow Corridors (Pure RL)**[/color]</span> | <span data-line-height="1.15">[color=#1f1f1f]Train the RL policy with the neutral 3-primitive tokens over thousands of stochastic arrival waves, with strong token-count penalties, FAF gate constraints, departure keep-out zones, and an optional spatial-entropy/corridor-overlap reward.[/color]</span>                | <span data-line-height="1.15">[color=#1f1f1f]Overlay 1,000+ rolled-out trajectories in the FAF frame as a density heatmap. Distinct trunk corridors, fan-out zones, or iso-distance delay arcs visually crystallize—and shift structurally as you vary arrival rate or wind.[/color]</span> | <span data-line-height="1.15">[color=#1f1f1f]Testing whether human TMA motifs naturally arise from physics + workload constraints.[/color]</span> |
| <span data-line-height="1.15">[color=#1f1f1f]**y>>>B. Bilevel Chart + Sequencer<<<**[/color]</span>  | <span data-line-height="1.15">[color=#1f1f1f]y>>>Separate **design time** from **operations**: an outer loop optimizes a compact static chart (a small graph of shared waypoints/arcs per entry fix), while an inner RL policy sequences live traffic using only minimal edit tokens *along that chart*.<<<[/color]</span> | <span data-line-height="1.15">[color=#1f1f1f]y>>>An actual, publishable static approach chart (explicit fixes and legs) co-designed to maximize the inner RL controller's throughput and fuel efficiency.<<<[/color]</span>                                                                 | <span data-line-height="1.15">[color=#1f1f1f]y>>>Producing an immediately actionable, controller-readable procedure chart.<<<[/color]</span>      |


Starting with **Approach A** is faster and reveals the physics right away: run a controlled sweep where you turn on congestion, departure keep-out zones, and the per-aircraft token penalty one by one, and inspect the resulting trajectory heatmaps in the FAF frame. If clean corridors form, you have an extraordinary empirical result; if they stay diffuse, you can directly measure how much fuel/delay you sacrifice by adding spatial-regularization pressure until a chart snaps into focus.

g> I think I prefer Approach B since we don't waste the learned policy!

# 4. Is a Neural Network needed?

Where a deep neural network *actually* justifies its place is in **<u>amortizing</u> live, coupled multi-aircraft sequencing under black-box 4D physics**. The Aircraft Sequencing and Scheduling Problem is strongly NP-hard, and once you jointly optimize landing order, lateral path stretching, and speed/descent profiles, classical exact solvers and constrained position-shifting methods face rapidly escalating compute costs as traffic density grows. Worse, Strangetide is a high-fidelity forward simulator rather than a tidy set of linear constraints you can hand to a MILP solver. When you have 8 to 15 aircraft converging with mixed speeds, wake categories, and wind, running combinatorial tree search from scratch with Strangetide in the inner loop quickly hits a wall.

In that specific bottleneck, a small Transformer trained with RLVR (like the Prefix-LM + simulator-probe setup in your research plan) earns its keep as a millisecond proposal generator. You pay the combinatorial search cost once during training so the network maps an arbitrary traffic state directly to a compact sequence of edit tokens, while Strangetide acts as the exact physics verifier. That also connects directly back to your chart-emergence goal in two ways classical static design struggles with:

- **Dynamic stress-testing:** A real approach chart is only good if an adaptive controller can smoothly sequence stochastic, overloaded arrival waves through it. Having a fast learned sequencer lets you evaluate emergent flow patterns—or score candidate static charts—across thousands of realistic, congested 4D waves rather than simplified steady-state path lengths.
- **Generalization across changing conditions:** If you want a single system that adapts zero-shot to shifting wind fields, runway reconfigurations, or new entry-fix layouts without re-solving an offline optimization problem from scratch every time, amortized neural inference genuinely pays off.

# 5. Evaluation


|                                                                                  |                                                                                        |                                                                                                                                                                                                                                                                                                                                                |
| -------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Layer**                                                                        | **Anti-Spaghetti Mechanism**                                                           | **What It Actually Does**                                                                                                                                                                                                                                                                                                                      |
| <span data-line-height="1.15">**Chart Parameterization** *(Hard)*</span>         | <span data-line-height="1.15">**Compact DAG / Merge-Tree Topology**</span>             | <span data-line-height="1.15">Limit the chart to a small budget of nodes (e.g., 1–2 merge fixes feeding a fixed stabilized final into the FAF, max 2–3 intermediate control points per entry fix). Low degrees of freedom prevent jagged routes by construction.</span>                                                                        |
| <span data-line-height="1.15">**Chart Geometry** *(Soft)*</span>                 | <span data-line-height="1.15">**Unique Corridor Length (Steiner-Tree Penalty)**</span> | <span data-line-height="1.15">Penalize the total *union* length of all chart legs (counting shared trunk segments only once). This creates mathematical pressure for separate entry flows to merge early into shared corridors or clean sequencing legs rather than meandering independently.</span>                                           |
| <span data-line-height="1.15">**Chart Topology** *(Hard/Soft)*</span>            | <span data-line-height="1.15">**Planarity / Crossing Penalty**</span>                  | <span data-line-height="1.15">Heavily penalize lateral leg intersections unless separated vertically by</span> $\ge 1{,}000\text{ ft}$ <span data-line-height="1.15">in nominal altitude profile. Real TMAs look tidy largely because controllers avoid level crossings.</span>                                                                |
| <span data-line-height="1.15">**Flyability &amp; PANS-OPS** *(Hard/Soft)*</span> | <span data-line-height="1.15">**Smoothness &amp; Turn-Spacing Bounds**</span>          | <span data-line-height="1.15">Enforce minimum leg length (</span>$\ge 2\text{–}3\text{ NM}$ <span data-line-height="1.15">so aircraft roll out cleanly between turns), bounded turn angles or minimum RF turn radii, and a mandatory stabilized segment (</span>$\ge 3\text{–}5\text{ NM}$<span data-line-height="1.15">) into the FAF.</span> |
| <span data-line-height="1.15">**Airspace Pressure** *(Environment)*</span>       | <span data-line-height="1.15">**Departure Keep-Out Zones &amp; Footprint**</span>      | <span data-line-height="1.15">Carve out 1–2 departure climb corridors (or noise/terrain polygons) and penalize the chart's convex-hull footprint. Without spatial constraints, the optimizer has no reason to stay compact.</span>                                                                                                             |
| <span data-line-height="1.15">**Inner Policy** *(Hard)*</span>                   | <span data-line-height="1.15">**Chart-Bound Edit Tokens**</span>                       | <span data-line-height="1.15">Do not let the inner sequencer vector aircraft freely in open space. Restrict live edits strictly to **on-chart levers** (speed + turn-in point), reserving off-chart vectors/holds as heavily penalized emergency fallbacks.</span>                                                                             |
| <span data-line-height="1.15">**Evaluation** *(Implicit)*</span>                 | <span data-line-height="1.15">**Multi-Wave Stochastic Batching**</span>                | <span data-line-height="1.15">Score every candidate chart across a *batch* of 20–50 varied arrival waves (different arrival bursts, wake mixes, and wind vectors). A jagged chart overfitted to one wave fails on the rest, naturally smoothing the geometry.</span>                                                                           |


# 6. Regularization

What actually makes your original idea stand out from standard TMA optimizers is **topology discovery**—not tuning the radius of a human-designed Point Merge arc, but letting 4D aircraft physics (Strangetide's fuel, drag, and descent energy) plus congestion dictate *which* structure should exist at all: doglegs, parallel fast/slow overtaking lanes, trombones, arcs, or hybrids humans don't normally draw.

To get that kind of genuine emergence **without** spaghetti and **without** pre-baking human procedure templates, there are two much less conventional regularization mechanisms that handle doglegs natively and work without a neural network.

## 6.1 Concave Airspace-Footprint Regularization ("Trail-Formation")

Keep your open TMA and expressive relative-heading edit tokens—including **doglegs** (depart nominal track by $\Delta\psi$ for distance $d$, then rejoin downstream) and speed changes—with zero pre-baked tracks.

To stop spaghetti from forming across a batch of arrival waves, discretize the TMA into a 2D spatial grid (or coarse 3D cells) and count how many simulated trajectories pass through each cell $c$, giving cell usage $\rho(c)$. Then add a **sub-additive (concave) airspace-usage penalty** to the batch objective:

$$
\mathcal{R}_{\text{footprint}} = \lambda \sum_{c} \rho(c)^{\alpha}, \qquad 0 < \alpha < 1 \quad (\text{e.g., } \alpha = 0.5)
$$

- **Why this math works:** Under a normal (convex) penalty, trajectories scatter to avoid crowding. Under a *concave* penalty ($\alpha < 1$), the **first** aircraft to enter an empty cell pays a steep cost ($1^{0.5} = 1$), while the 10th aircraft reusing that same cell adds almost nothing ($\sqrt{10} - \sqrt{9} \approx 0.16$). It is the exact mathematical mechanism behind emergent trail networks and slime-mold/Steiner branching.
- **How a chart emerges instead of spaghetti:** Solve a batch of 30–50 congested waves iteratively (solve wave $\to$ update the shared cell-usage map $\rho(c)$ so reused airspace becomes "cheaper" $\to$ re-solve). Scattered doglegs spontaneously snap together onto shared trunks, and only branch into a **standardized dogleg bypass**, **parallel overtaking lane**, or **wide delay fan** when Strangetide's 4D separation and descent-energy physics prove that a single shared corridor cannot absorb the traffic.
- **Getting Design B out at the end:** Once the spatial density map stabilizes into crisp corridors, you fit a clean discrete waypoint/leg chart directly onto the converged skeleton.

## 6.2 Unconstrained Waypoint-Pool Discovery (Free-Topology Graph) — not used

If you want a discrete, publishable chart directly inside the optimization loop—still without pre-baking "trombone" or "PMS"—drop the "one track per entry" structure and give the outer optimizer a **floating pool of** $M$ **unconstrained waypoints** (say $M = 8\text{--}12$ coordinates in the TMA, plus the FAF).

During a live arrival wave, any aircraft can fly any short acyclic path through that shared waypoint pool (e.g., 0, 1, or 2 intermediate fixes between its entry and the FAF), plus a speed restriction:

- `Entry -> FAF`: unperturbed direct arrival.
- `Entry -> W1 -> FAF`: a pure **dogleg** off the nominal track.
- `Entry -> W1 -> W2 -> FAF`: a deeper dogleg, **trombone**, or downwind extension.
- `Entry -> W1 -> W2 -> W3 -> W4 -> FAF`: a discretized **Point Merge arc** (if the outer optimizer places `W1..W3` at equal distance from `W4`).
- `Entry -> W_fast -> FAF` alongside `Entry -> W_slow -> FAF`: **speed-segregated parallel lanes** if mixed wake/aircraft types benefit from overtaking in 4D descent.

Spaghetti is impossible by construction because every flight across every wave has to share the same small budget of $M$ fixes—yet you never told the optimizer whether to build doglegs, lanes, trombones, or arcs. Even better, every path compiles straight into Strangetide `TF`/`DF` legs with zero ray-intersection hacks.

## 6.3 Comparing the Two Without a Neural Network — not used


| **Dimension**                | **1. Concave Footprint ("Trail-Formation")**                                                                   | **2. Free-Topology Waypoint Pool**                                                                                  |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| **How doglegs appear**       | Free lateral vector/dogleg edits that coalesce into shared bypass trails                                       | Direct 1-fix (`Entry -> W_k -> FAF`) or 2-fix detours                                                               |
| **How spaghetti is blocked** | Soft concave penalty ($\sum \rho(c)^\alpha$) forces reuse of airspace                                          | Hard information bottleneck (only $M$ shared fixes exist)                                                           |
| **Zero-NN prototype**        | Alternating loop: greedy/beam wave solver on Strangetide $\leftrightarrow$ update spatial cost field $\rho(c)$ | Outer CMA-ES over $M$ fix locations $\leftrightarrow$ inner shortest-feasible-path + speed sequencer on Strangetide |
| **Research novelty**         | Strongest "pure emergence" story—watches procedures crystallize from blank airspace                            | Cleanest operational output—directly discovers novel discrete waypoint charts and sequencing policies together      |


Notice that both mechanisms also let you run a genuinely revealing experiment: sweep congestion, fleet speed heterogeneity, and the sparsity knob ($\lambda$ or $M$), and watch **phase transitions** in the optimal chart—seeing the exact point where 4D fuel-and-energy physics switches from direct trunks, to localized doglegs, to parallel overtaking lanes, to full delay fans.