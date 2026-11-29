Implementation plan elaborated from [1128\_Automated\_Procedure\_Design.md](1128_Automated_Procedure_Design.md)

# 1. System Architecture: Two-Phase Bilevel Pipeline

To get genuine emergence *without* pre-baking human templates (Point Merge, trombones) and *without* throwing away the operational sequencer, split the framework into two sequential phases that share the same Strangetide evaluation core:

- **Phase 1 — Emergent Topology Discovery (Trail-Formation MM):** An outer loop evolves a shared airspace-usage field $\rho(c)$ across a batch of stochastic arrival waves using **Majorization-Minimization (MM)** on your concave penalty. The inner loop solves each wave in parallel using your neutral 3-primitive edit grammar (`VECTOR`, `ARC`, `SPEED` + stabilized FAF join). Scattered doglegs are encouraged to coalesce into shared trunks and standardized bypasses—and, as testable hypotheses when operationally justified under congestion, overtaking lanes or delay fans (see illustrative figures below).

  The simulated FAF-frame figures below illustrate these five regimes (baseline unregularized doglegs followed by the four emergent topologies):
  ![Simulated FAF-frame trajectories at lambda = 0 showing scattered, uncoordinated doglegs forming diffuse airspace spaghetti](_assets/1118_strangetide/1128_elaborted_implementation_for_tma_design.md/py-scattered-doglegs.1.41a02410bd.png)
  ![Simulated FAF-frame trajectories under concave MM showing scattered flows collapsing onto shared feeder trunks and a stabilized final](_assets/1118_strangetide/1128_elaborted_implementation_for_tma_design.md/py-shared-trunks.1.6f8f3b608f.png)
  ![Simulated FAF-frame trajectories showing a nominal shared trunk with a single standardized dogleg bypass for discrete delay absorption](_assets/1118_strangetide/1128_elaborted_implementation_for_tma_design.md/py-standardized-bypasses.1.70e452c897.png)
  ![Simulated FAF-frame trajectories showing parallel speed-segregated overtaking lanes for fast light/medium and slow heavy aircraft](_assets/1118_strangetide/1128_elaborted_implementation_for_tma_design.md/py-overtaking-lanes.1.6f60adc680.png)
  ![Simulated FAF-frame trajectories under heavy overload showing a structured delay fan with graduated delay rungs](_assets/1118_strangetide/1128_elaborted_implementation_for_tma_design.md/py-delay-fans.1.834caeeedc.png)
- **Phase 2 — Discrete Chart Extraction &amp; Polish (Approach B):** Once $\rho(c)$ stabilizes, extract a clean discrete waypoint/arc graph (compiled into Strangetide `TF`/`RF` legs under prototype geometric/flyability assumptions), then lock the inner sequencer to **on-chart levers only** (speed + branch/turn-in) and optionally run a lightweight derivative-free polish on the few extracted fix coordinates.

```mermaid
flowchart TD
    subgraph Outer["Outer Loop (Design Time — Airspace Field & Chart)"]
        A["1. Compute Cell Marginal Costs w(c) (blurred in Exploration; exact MM in Final Stage)"]
        B["3. Aggregate Wave Footprints (EMA in Exploration; Surrogate-Descent Accept in Final Stage)"]
        C["4. Update Motif Archive & Step Annealing -> Freeze for Fixed-Objective MM"]
        D["5. Converged? Extract Transition-Preserving Chart (TF/RF) & Phase 2 Polish"]
    end

    subgraph Inner["Inner Loop (Operations — Parallel Per Wave, Zero-NN)"]
        E["Priority-Ordered Sequential Beam Search (with CPS +/- 2)"]
        F["Candidate Generator: Motif Archive -> Fresh Neutral Edits"]
        G["Stage 1: Fast Kinematic + Grid-Cost Pre-Screen"]
        H["Stage 2: Strangetide 4D Verification (Top-K Only)"]
        I["1-opt Local Refinement Pass"]
        E --> F --> G --> H --> I
    end

    A -->|"w(c) + Motif Archive"| Inner
    Inner -->|"Wave Trajectories + Metrics"| B
    B --> C
    C -->|"Next Iteration"| A
    C -->|"Converged"| D
```

---

# 2. Mathematical Core: Decoupling the Batch via Majorization-Minimization

Let a fixed batch of $B$ stochastic arrival waves ($B \approx 30\text{–}50$) be discretized over a **coarse 3D FAF-frame grid** (horizontal cells $(x, y)$ plus $1{,}000\text{–}2{,}000\text{ ft}$ altitude bands $z$).

> **Design recommendation (3D cells + arc-length occupancy):**
>
> 1. Use **altitude-binned 3D cells** instead of pure 2D cells. In pure 2D, two flows crossing at different altitudes would *attract* each other to share the cell, creating false crossings. Binning $z$ in $1{,}000\text{–}2{,}000\text{ ft}$ layers ensures only co-altitude flows merge into trails.
> 2. Measure occupancy $\Delta \rho_b(c)$ as **arc-length traversed (NM)** (or binary hit per aircraft) in cell $c$, *not* timestep count—otherwise slower aircraft are unfairly penalized for lingering in a cell.

### Batch Objective

For a frozen wave bank $B$, grid, and penalty parameters $(\lambda, \alpha, \epsilon)$:

\[
\min_{\{\tau_b\}_{b=1}^B} \; \frac{1}{B} \sum_{b=1}^{B} J_{\text{ops}}(\tau_b) \;+\; \lambda \sum_{c} \big(\rho(c) + \epsilon\big)^{\alpha}, \qquad 0 < \alpha < 1
\]

where $\rho(c) = \frac{1}{B}\sum_{b=1}^{B} \Delta \rho_b(c)$ is the raw trajectory occupancy averaged across the $B$ waves, and $\epsilon > 0$ prevents an infinite derivative at $\rho(c) = 0$.

If spatial smoothing is desired inside the final objective itself, define the penalty explicitly on $G\rho$ for a fixed linear smoothing operator $G$:

\[
\min_{\{\tau_b\}_{b=1}^B} \; \frac{1}{B} \sum_{b=1}^{B} J_{\text{ops}}(\tau_b) \;+\; \lambda \sum_{c} \big((G\rho)(c) + \epsilon\big)^{\alpha}, \qquad 0 < \alpha < 1
\]

(setting $G = I$ recovers the unsmoothed raw-occupancy penalty above).

### Why MM Decouples the Waves — and When Descent Actually Holds

Because $f(u) = \lambda(u + \epsilon)^\alpha$ is concave for $0 < \alpha < 1$, it is globally upper-bounded at iterate $k$ by its tangent plane evaluated at the **actual occupancy** $\rho^{(k)}$ **of the currently accepted trajectories** $\{\tau_b^{(k)}\}_{b=1}^B$. For the raw-occupancy objective ($G = I$), the exact marginal cell weights are:

\[
w^{(k)}(c) = \lambda \cdot \alpha \cdot \big(\rho^{(k)}(c) + \epsilon\big)^{\alpha - 1}
\]

When the penalty is defined on $G\rho$, applying the chain rule (adjoint $G^\top$) yields the exact marginal weights applied to each wave's **raw** path occupancy $\Delta\rho_b$:

\[
w^{(k)} = G^\top \!\left[\lambda \alpha \big(G\rho^{(k)} + \epsilon\big)^{\alpha - 1}\right]
\]

Substituting this linear upper bound into the batch objective **completely decouples the** $B$ **waves**:

\[
\min_{\tau_b} \; J_{\text{ops}}(\tau_b) + \sum_{c} w^{(k)}(c) \, \Delta \rho_b(c) \qquad \forall b \in \{1, \dots, B\}
\]

- **Empty airspace** carries a high marginal toll ($\lambda \alpha \epsilon^{\alpha - 1}$ when $G = I$).
- **Established corridors** carry a near-zero marginal toll.
- Every wave $b$ can be solved **independently in parallel across CPU cores**.

> **Important distinction (Annealing Exploration vs. True MM Descent):**
> The per-wave decoupling above is valid for any weight field $w^{(k)}$, **but monotone MM descent does not hold during the annealed exploration stage**. Computing $w^{(k)}$ from a blurred, EMA-damped field $\tilde{\rho}^{(k)}$ produces a tangent that need not touch the raw-occupancy objective at the current trajectories $\{\tau_b^{(k)}\}$, and changing the mini-batch $B_k$, grid resolution, or $(\sigma_k, \lambda_k, \alpha_k, \epsilon_k)$ changes the objective itself from one iteration to the next.
>
> **MM guarantees descent only when the majorizer touches the current objective and the accepted step does not increase that majorizer.** Accordingly, Phase 1 keeps annealing/EMA strictly as an **exploration stage**, followed by a **fixed-objective MM final stage** (§4.1) in which:
>
> 1. The wave bank $B$, grid, smoothing operator $G$ (either $I$ or fixed), and $(\lambda, \alpha, \epsilon)$ are **frozen**.
> 2. Weights $w^{(k)}$ are computed directly from the **currently accepted trajectories' occupancy** $\rho^{(k)}$ (no EMA damping, and using $G^\top[\lambda\alpha(G\rho^{(k)}+\epsilon)^{\alpha-1}]$ if $G \ne I$).
> 3. Each wave's **previous accepted feasible solution** $\tau_b^{(k)}$ **is included among its candidates**, and a proposed update $\tau_b^{(k+1)}$ is accepted **only if** it is feasible (§3.2) and its linear surrogate cost $J_{\text{ops}}(\tau_b) + \langle w^{(k)}, \Delta\rho_b \rangle$ is no higher than that of $\tau_b^{(k)}$.
> 4. Because descent only requires *improving on (or matching) the incumbent* on the touching majorizer, the inner beam search can remain **approximate** while preserving guaranteed non-increasing objective values across iterations.

**Exposition.** This is MM, which is a form of Graduated Non-Convexity (GNC). This is also a **first-order Taylor series approximation** (linearization) of the concave penalty around the current accepted iterate $\rho^{(k)}$. For $G = I$, the first-order Taylor expansion of $f(\rho) = \lambda(\rho + \epsilon)^\alpha$ at $\rho^{(k)}(c)$ is:

\[
f(\rho(c)) \le f\big(\rho^{(k)}(c)\big) + \underbrace{f'\big(\rho^{(k)}(c)\big)}_{w^{(k)}(c)} \cdot \big(\rho(c) - \rho^{(k)}(c)\big)
\]

with equality at $\rho = \rho^{(k)}$ (and for general $G$, $\sum_c f((G\rho)(c)) \le \sum_c f((G\rho^{(k)})(c)) + \langle w^{(k)}, \rho - \rho^{(k)} \rangle$ with $w^{(k)} = G^\top[\lambda\alpha(G\rho^{(k)}+\epsilon)^{\alpha-1}]$). When optimizing over wave trajectories $\tau_b$, the constant terms drop out, leaving the decoupled linear cost $\sum_c w^{(k)}(c)\,\Delta\rho_b(c)$ (and the $\frac{1}{B}$ factor shared with $\frac{1}{B}\sum_b J_{\text{ops}}(\tau_b)$ cancels out). Because concavity ensures the tangent never lies below $f$, any accepted update $\{\tau_b^{(k+1)}\}$ whose surrogate cost is no greater than that of $\{\tau_b^{(k)}\}$ is guaranteed not to increase the true fixed concave objective.

---

# 3. Inner Loop Design (The Sequencer)

The inner loop takes a single arrival wave (e.g., 8–15 aircraft with entry fixes, wake classes, initial speeds/altitudes, and wind) plus the current cell-weight field $w^{(k)}(c)$ and outputs a conflict-free 4D trajectory set $\tau_b$.

### 3.1 Action Space (Chart-Neutral Grammar)

Each aircraft $i$ gets a short edit chain $e_i$ of length $L_i \in \{0, 1, 2\}$ (hard-capped at 2–3):

1. `SPEED(t_start, cas)` — discrete CAS targets (e.g., nominal $\pm \{10, 20, 30\}\text{ kt}$ within envelope).
2. `VECTOR(t_start, delta_hdg, dist)` — relative turn $\Delta\psi \in \{\pm 20^\circ, \pm 30^\circ, \pm 45^\circ, \pm 60^\circ, \pm 90^\circ\}$, leg length $d \in [2, 15]\text{ NM}$.
3. `ARC(t_start, turn_radius, sweep_angle)` — constant-radius turn ($R \ge R_{\min}(\text{CAS})$).
4. **Deterministic Stabilized Join:** Appended automatically after the last token—intercepts the extended final approach axis ($-x$) at $s_{\text{join}} \ge 4\text{ NM}$ before the FAF with intercept angle $\in \{20^\circ, 30^\circ\}$ and mandatory FAF altitude/CAS gate.

### 3.2 Feasibility Acceptance Rule &amp; Operational Cost $J_{\text{ops}}(\tau_b)$

Separate **hard feasibility** from the **soft operational objective** rather than folding safety or gate violations into steep additive penalties:

- **Hard Wave Acceptance Rule (Mandatory Gate):** A wave solution $\tau_b$ is **feasible and accepted** if and only if:
  1. **Every aircraft in the wave is served** (no dropped or unscheduled flights).
  2. **Every modeled hard check passes** in Strangetide: wake-dependent 4D pairwise separation, departure keep-out zone clearance, and FAF stabilization gate compliance (see [1128\_Automated\_Procedure\_Design.md](1128_Automated_Procedure_Design.md)).
  - Any wave failing these checks is marked **incomplete/infeasible** and is never accepted as a valid improvement in the sequencer or Phase 1 MM loop.
  - **Separate Reporting Rule:** Incomplete waves and (in Phase 2) any off-chart interventions must be **reported separately** from fuel and delay metrics. Otherwise a procedure or chart can appear to save fuel or delay simply by failing on its hardest traffic.
- **Soft Operational Cost (Evaluated Only on Feasible Trajectories):** For each served aircraft $i$ in a feasible wave $b$:

\[
J_{\text{ops}, i} = w_{\text{fuel}} \cdot \text{Fuel}_i + w_{\text{delay}} \cdot \Delta t_i + w_{\text{tok}} \cdot L_i + P_{\text{cross}}(\tau_i)
\]

  where $L_i$ is the token count (the $N_{\text{clr}}$ information bottleneck) and $P_{\text{cross}}$ is a soft structural penalty on co-altitude crossings with $< 1{,}000\text{ ft}$ vertical separation (a prototype simulation threshold; see §4.2).

### 3.3 Multi-Aircraft Sequencing Algorithm

> **Mental model:**
>
> 1. **Initial order (FIFO / FCFS):** First, all $N$ aircraft in the wave are sorted by their unperturbed nominal ETA at the FAF ($t_i^0$). Let's call that baseline order $A_1, A_2, A_3, \dots, A_N$, with baseline rank $r_0(A_i) = i$.
> 2. **Step-by-step placement with standard CPS + Beam:** Instead of strictly locking in $A_1$, then $A_2$, then $A_3$ one by one:
>    - Each aircraft's final sequence position $m(i)$ must satisfy **both** CPS rank bounds: $r_0(i) - \text{CPS} \le m(i) \le r_0(i) + \text{CPS}$.
>    - At step $m$, an unscheduled aircraft $i$ is eligible only if $r_0(i) \le m + \text{CPS}$. Simultaneously, every unscheduled aircraft $j$ has a **deadline position** $d(j) = r_0(j) + \text{CPS}$: if any unscheduled aircraft has $d(j) = m$, it **must** be placed at step $m$, and any partial sequence that misses a deadline ($d(j) < m$) is pruned immediately. (This prevents repeated postponement—for instance, with $\text{CPS} = 2$ on $A, B, C, D$, $A$ must be scheduled by step $m = 3$, ruling out $B, C, D, A$ where $A$ shifts by 3.)
>    - For each eligible candidate aircraft, the sequencer computes its beam-state target time $t_{\text{slot}}$, generates $M \approx 30\text{–}60$ candidate edit chains (0–2 `SPEED`/`VECTOR`/`ARC` tokens + stabilized join), screens them analytically (Stage 1), verifies the top $K \approx 4\text{–}6$ in Strangetide against any already-scheduled aircraft (Stage 2, widening if all top-$K$ fail), and finds the best feasible trajectory for that aircraft.
>    - It keeps only the **top** $W \approx 3\text{–}4$ **lowest-cost feasible partial sequences** (the "beam") to carry forward to step $m + 1$.
>
> **Evaluation Scope.**
>
> 1. **During the beam search (steps** $m = 1, \dots, N$**):** When you are evaluating candidate edit chains for the next aircraft $i$, you only check 4D pairwise separation against the **already-scheduled aircraft** ($\tau_{<i}$) in that partial sequence:
>    - **§3.3 (Stage 2)** verifies hard 4D pairwise separation in Strangetide *"against already-scheduled aircraft* $\tau_{<i}$*."*
>    - The remaining $N - m$ unscheduled aircraft do not have final trajectories yet, so they are not included in the cost or separation check at step $m$. Instead, they will have to route around the aircraft that were placed before them.
> 2. **During the 1-opt refinement pass (after all** $N$ **aircraft are placed):** Because placing aircraft sequentially without looking ahead at unscheduled flights can lead to slightly myopic choices for the earliest aircraft, **§3.3 (Step 4)** runs one cleanup pass at the very end. At *that* point, all $N$ aircraft have trajectories, so when it re-optimizes one of the top 2–3 highest-cost (or conflict-bearing) aircraft, it **does** hold all other $N - 1$ aircraft's trajectories fixed.

1. **Baseline Nominal Pass &amp; Reachable Windows (Cached):** Simulate every aircraft's unperturbed `Direct -> Stabilized Join` trajectory once per wave (cache it—it never changes across outer iterations) to get its nominal FAF ETA $t_i^0$, FCFS rank $r_0(i)$, and envelope-based reachable FAF arrival window $[t_i^{\min}, t_i^{\max}]$.
2. **Priority Ordering with Standard Constrained Position Shifting (CPS):**
   - Sort aircraft by $t_i^0$ (FCFS order, ranks $r_0(i) \in \{1, \dots, N\}$).
   - Maintain a search beam of width $W \approx 3\text{–}4$ over feasible partial sequences.
   - Enforce **both** standard CPS bounds on every aircraft's final assigned rank $m(i)$:
     \[
     r_0(i) - \text{CPS} \;\le\; m(i) \;\le\; r_0(i) + \text{CPS}
     \]
   
     Specifically, at step $m \in \{1, \dots, N\}$:
     - **Deadline check &amp; pruning:** Let $d(j) = r_0(j) + \text{CPS}$ for every unscheduled aircraft $j$. Prune any partial sequence with an unscheduled aircraft satisfying $d(j) < m$. If an unscheduled aircraft has $d(j) = m$, it is **forced** to be the sole candidate placed at step $m$.
     - **Advance bound:** Otherwise, allow selecting from all unscheduled aircraft $i$ with $r_0(i) \le m + \text{CPS}$ (e.g., $\text{CPS} = 2$ permits overtaking and wake-pair reordering without $N!$ explosion while strictly preventing an aircraft from being postponed more than $\text{CPS}$ places).
3. **Target Slot Time** $t_{\text{slot}}$ **&amp; 2-Stage Candidate Evaluation per Aircraft:**
   - **Beam-state target time** $t_{\text{slot}}(i)$**:** Define the **scheduling point** at the **FAF** $(0, 0)$. For a given beam state containing already-scheduled trajectories $\tau_{<m}$ with verified FAF arrival times $\{t_p\}_{p \in \tau_{<m}}$ and wake/runway leader–follower time spacing $\Delta t_{\text{sep}}(p, i)$, compute the earliest separation-legal FAF arrival time:
     \[
     t_{\text{sep}}(i) = \max_{p \in \tau_{<m}} \big(t_p + \Delta t_{\text{sep}}(p, i)\big) \qquad (\text{with } t_{\text{sep}}(i) = -\infty \text{ for } m = 1)
     \]
   
      Intersect this with aircraft $i$'s reachable FAF arrival window $[t_i^{\min}, t_i^{\max}]$:
     - If $t_{\text{sep}}(i) > t_i^{\max}$, aircraft $i$ cannot legally reach the FAF in time behind its leaders; prune this candidate/branch immediately as infeasible.
     - Otherwise, set the beam-state target time to $t_{\text{slot}}(i) = \max\!\big(t_i^{\min},\, t_{\text{sep}}(i)\big)$ (targeting nominal $t_i^0$ when $t_{\text{sep}}(i) \le t_i^0$ unless slight speedup/delay improves cost) and required delay to $\Delta t_{\text{req}} = t_{\text{slot}}(i) - t_i^0$.
   - **Generate** $M \approx 30\text{–}60$ **candidate edit chains for aircraft** $i$**:**
     - **First 50% (Recycled):** Pull from the outer loop's **Motif Archive** for `(entry_fix, required_delay_bucket)` (see §5).
     - **Second 50% (Exploratory):** Sample/enumerate fresh `SPEED`, `VECTOR`, `ARC` edits parameterized to roughly hit $\Delta t_{\text{req}} = t_{\text{slot}}(i) - t_i^0$.
   - **Stage 1 — Fast Kinematic Pre-Screen (\~0.05 ms/candidate):** Compute analytical 2D/3D Dubins/TF-VM-RF path length, approximate ETA at the FAF, check keep-out polygons, and integrate the exact grid cost $\sum_{c \in \text{path}} w^{(k)}(c)$. Discard anything that violates keep-out zones or whose approximate FAF ETA misses the target arrival window around $t_{\text{slot}}(i)$ by $> 25\text{ s}$.
   - **Stage 2 — Strangetide 4D Verification (Top-**$K$**,** $K \approx 4\text{–}6$**) + Explicit Fallback:** Run Strangetide on the top-$K$ surviving candidates to verify exact fuel, descent energy, wind drift, FAF gate compliance, keep-out clearance, and 4D pairwise separation against already-scheduled aircraft $\tau_{<i}$. Pick the lowest-cost **feasible** trajectory (§3.2).
     - **Widening on failure:** If **all top-**$K$ **candidates fail verification**, do *not* accept an infeasible trajectory. Widen the search in tiers: (i) verify the next batch of Stage 1 survivors (up to all $M$ candidates), then (ii) relax the $25\text{ s}$ pre-screen tolerance and sample an expanded exploratory batch. If no feasible trajectory is found after widening, mark that partial sequence infeasible and prune it. **Log every widening event and terminal failure** (wave ID, aircraft ID, widening tier, and recovery vs. failure outcome).
     - **Small-wave filter calibration:** On small calibration waves, verify **every generated candidate** in Strangetide (disabling Stage 1 rejection and top-$K$ truncation) to measure how often the fast kinematic pre-screen discards the *only* feasible option and tune the $25\text{ s}$ window and $K$ empirically.
4. **1-opt Local Refinement (Coordinate Descent):**
   - After all aircraft in the wave are placed, run **1 pass** over the top 2–3 highest-cost aircraft, re-optimizing each one against the fixed trajectories of all other aircraft and accepting the replacement only if it passes all hard feasibility checks (§3.2) and reduces cost. This fixes greedy myopic choices made early in the wave at minimal compute cost.

---

# 4. Outer Loop Design (Field Evolution &amp; Chart Extraction)

### 4.1 Phase 1 Outer Loop (Exploration + Fixed-Objective MM Final Stage)

Split Phase 1 into an **annealed exploration stage** (heuristic continuation to break symmetry and escape poor local basins) followed by a **fixed-objective MM final stage** (guaranteed monotone descent on a frozen objective):

#### Stage 1 — Annealed Exploration ($K_{\text{explore}} \approx 15\text{–}30$ iterations, heuristic)

1. **Spatial Smoothing (Attraction Kernel):** Apply a 2D Gaussian blur of width $\sigma_k$ to the current density map $\rho^{(k)}$ along $(x, y)$ (keeping altitude bands separate) to get $\tilde{\rho}^{(k)} = G_{\sigma_k} * \rho^{(k)}$.
2. **Compute Exploratory Marginal Tolls:**
   \[
   w^{(k)}(c) = \lambda_k \cdot \alpha_k \cdot \big(\tilde{\rho}^{(k)}(c) + \epsilon_k\big)^{\alpha_k - 1}
   \]
3. **Parallel Wave Batch Solve:** Dispatch the current mini-batch of $B_k$ waves (fixed Common Random Numbers) to worker processes running the Inner Loop (§3).
4. **Damped Footprint Update (EMA):** Aggregate the accepted batch occupancy $\rho_{\text{new}}(c) = \frac{1}{B_k}\sum_b \Delta\rho_b(c)$ and update with damping $\eta \in [0.3, 0.5]$:
   \[
   \rho^{(k+1)}(c) = (1 - \eta)\,\rho^{(k)}(c) + \eta\,\rho_{\text{new}}(c)
   \]
5. **Update Motif Archive:** Record feasible edit chains that achieved low total cost and high corridor reuse into the per-entry-fix archive; prune dominated/unused motifs.
6. **Step Annealing Schedule:** Advance $(\sigma_k, \lambda_k, \alpha_k, \epsilon_k, B_k)$ (see §5). *(Because the objective parameters, wave bank, and blurred/EMA reference field change across iterations, Stage 1 does not claim strict MM descent.)*

#### Stage 2 — Fixed-Objective MM Final Stage ($K_{\text{MM}} \approx 10\text{–}20$ iterations, monotone descent)

Once annealing completes, **freeze** the full wave bank $B$, the 3D grid, the penalty parameters $(\lambda, \alpha, \epsilon)$, and the smoothing operator $G$ (either $G = I$ for unsmoothed raw occupancy, or a fixed kernel $G$ explicitly defined in the final objective). Turn **off** EMA damping ($\eta = 1$). Initialize with the best feasible trajectory set $\{\tau_b^{(0)}\}_{b=1}^B$ from Stage 1, and iterate:

1. **Exact Occupancy from Accepted Trajectories:** Compute $\rho^{(k)}(c) = \frac{1}{B}\sum_{b=1}^{B} \Delta\rho_b^{(k)}(c)$ directly from the currently accepted wave trajectories $\{\tau_b^{(k)}\}_{b=1}^B$.
2. **Exact Touching-Majorizer Weights:**
   - Unsmoothed final objective ($G = I$): $w^{(k)}(c) = \lambda \alpha \big(\rho^{(k)}(c) + \epsilon\big)^{\alpha - 1}$.
   - Smoothed final objective on $G\rho$: $w^{(k)} = G^\top\!\left[\lambda \alpha \big(G\rho^{(k)} + \epsilon\big)^{\alpha - 1}\right]$.
3. **Parallel Wave Solve with Incumbent Retained:** Solve each wave $b \in \{1, \dots, B\}$ in parallel with the approximate beam sequencer (§3), **including wave** $b$**'s previous accepted feasible solution** $\tau_b^{(k)}$ **among its evaluated candidates**.
4. **Surrogate-Descent Acceptance Rule:** Accept the candidate $\hat{\tau}_b$ as $\tau_b^{(k+1)}$ **only if** it passes the hard wave feasibility rule (§3.2) and satisfies:
   \[
   J_{\text{ops}}(\hat{\tau}_b) + \sum_c w^{(k)}(c)\,\Delta\rho(\hat{\tau}_b)(c) \;\le\; J_{\text{ops}}(\tau_b^{(k)}) + \sum_c w^{(k)}(c)\,\Delta\rho(\tau_b^{(k)})(c)
   \]

   Otherwise keep $\tau_b^{(k+1)} = \tau_b^{(k)}$.
5. **Update Motif Archive &amp; Stopping Criterion:** Update the archive with newly accepted feasible trajectories. Stop when zero waves update, the true batch objective decrease falls below tolerance, or $\|\rho^{(k+1)} - \rho^{(k)}\|_1 / \|\rho^{(k)}\|_1 < 2\%$ with operational KPIs plateaued.

### 4.2 Phase 2: Discrete Chart Extraction &amp; Approach B Polish

Once $\rho^*(c)$ has crystallized into sharp corridors:

1. **Transition-Preserving Graph Extraction &amp; Fitting:**
   - **Record ordered 3D transitions:** From every accepted trajectory in the converged Phase 1 solution, store the ordered sequence of 3D cell transitions—including vertical transitions between altitude bands—as directed transition counts (and incoming-to-outgoing turn pairs through each cell).
   - **Locate centerlines with density, connect turns with transitions:** Use the flow-weighted density $\rho^*(c)$ to locate candidate corridor centerlines (medial axis / ridge polylines) from each entry fix to the FAF, but determine **which turns and merges actually exist** strictly from the observed ordered transitions. Two flows crossing the same $(x, y, z)$ cell without observed aircraft turning from one flow onto the other must **not** be fused into an invented junction.
   - **Replay-gated pruning of rare branches:** Do not drop low-frequency branches using a blind occupancy cutoff (e.g., a bypass used in 2 of 50 waves falls below a $5\%$ threshold even if those 2 congested waves cannot be served without it). Before deleting any candidate rare branch, **disable it and replay the waves that used it**; delete the branch only if all affected waves remain feasible without unacceptable operational degradation.
   - Simplify the transition-consistent branches via Ramer-Douglas-Peucker + circular-arc fitting into a compact DAG of Strangetide `TF` and `RF` legs, applying the following **prototype simulation assumptions** *(provisional placeholders until each value is traced to the applicable procedure design criteria)*:
     - Minimum leg length $\ge 2.5\text{ NM}$ *(prototype assumption)*.
     - Minimum RF radius $R \ge R_{\min}$ for the nominal CAS band *(prototype assumption)*.
     - Mandatory stabilized final $\ge 4\text{ NM}$ into the FAF *(prototype assumption)*.
     - Vertical separation $\ge 1{,}000\text{ ft}$ at any lateral crossing *(prototype assumption)*.
   - **Validation scope note:** Full ICAO procedure design and validation also cover **protected areas, obstacle and terrain data, navigation data, and flyability**. A successful Strangetide replay answers a **narrower simulation question** (4D kinematic trajectory feasibility under the modeled aircraft performance, wind, and constraints) and should not be equated with formal procedure certification.
2. **Chart-Bound Inner Sequencer (Reusable Operational Policy):**
   - Replace free `VECTOR`/`ARC` tokens with **on-chart levers**: `(branch_id, turn_in_distance_or_node, cas)`.
   - **Chart-only acceptance &amp; separate fallback reporting:** Apply the hard wave acceptance rule (§3.2) strictly using **on-chart levers only** to determine **complete chart-only waves**. If an optional off-chart tactical intervention mode is tested as a fallback, log and report **incomplete chart-only waves** and **off-chart interventions separately** rather than blending them into chart-only fuel/delay scores.
   - **Explicitly define `turn_in_distance_or_node`:** Specify upfront which operational mode is evaluated, because the choice directly changes what the **"price of structure"** measures:
     - **Charted-node-only (`turn_in_node`):** Transitions between legs/branches and turn-ins toward the merge/final are permitted *only* at discrete charted waypoints (a strict fixed-route graph).
     - **Continuous tactical turn-in (`turn_in_distance`):** Aircraft may turn in continuously at an along-track distance $s_{\text{turn}}$ along a charted sequencing leg or arc (analogous to tactical direct-to/turn-in along a trombone downwind or Point Merge leg).
     Always report which mode is active (or evaluate both side by side) when quoting the fuel/delay gap relative to the free sequencer.
3. **Optional Geometry Polish (Small Derivative-Free Loop):**
   - The extracted chart has only $6\text{–}15$ continuous parameters (shared merge/branch waypoint $(x, y)$ coordinates and arc radii).
   - Run 20–40 iterations of **CMA-ES or Powell/coordinate search** over those few parameters, scoring each candidate chart on the full 50-wave batch using the fast chart-bound inner sequencer.

---

# 5. Acceleration &amp; Symmetry-Breaking Tricks (take the predicted to be highest signal ones first to apply, if the results are not good, we can include more later).

Your intuition about dogleg degeneracy, trajectory recycling, and annealing is **the exact mathematical bottleneck** of concave trail-formation. Here is a concrete toolkit to solve it cleanly without neural networks:


| Trick                                                           | Problem It Solves                                                                                                               | How to Implement Simply                                                                                                                                                                                                                                                                                                                                                                                            |
| :--------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **1. Gaussian Blur** $\sigma_k$ **+ Coarse-to-Fine Grid**       | **Dogleg translation degeneracy:** two identical doglegs 3 NM apart land in different 1 NM cells and never attract each other.  | Start with cell size $2\text{ NM}$ and Gaussian blur $\sigma_0 = 4\text{ NM}$ during Stage 1 exploration so nearby doglegs fall inside each other's attraction basin. Anneal $\sigma_k: 4\text{ NM} \to 2\text{ NM} \to 0.5\text{ NM} \to 0$ (or fix $G$ explicitly in Stage 2 with adjoint weights $G^\top[\dots]$).                                                                                              |
| **2. Motif Archive (Edit Recycling)**                           | **Early symmetry breaking &amp; compute waste:** avoids rediscovering the same dogleg/arc from scratch across 50 waves.         | Maintain a dict keyed by `(entry_fix, delay_bucket_30s)` storing the top $N=8$ edit chains (scored by frequency $\times$ cost). Always test archived edits *first* in the inner loop; only sample fresh edits for exploration.                                                                                                                                                                                     |
| **3. Homotopy / Continuation on** $(\lambda, \alpha, \epsilon)$ | **Premature freezing:** high $\lambda$ and low $\alpha$ at iteration 0 locks in whatever noisy random paths appeared first.     | **Stage A (iters 1–5):** $\lambda \approx 0$ (pure physics + separation establishes feasible delay distribution). **Stage B (iters 6–20):** ramp $\lambda: 0 \to \lambda_{\max}$, anneal $\alpha: 0.85 \to 0.50$, $\epsilon: 0.5 \to 0.05$. **Stage C (Fixed-Objective MM, §4.1 Stage 2):** freeze wave bank, grid, $G$, and $(\lambda, \alpha, \epsilon)$, disable EMA, and enforce surrogate-descent acceptance. |
| **4. EMA Density Damping (**$\eta \approx 0.4$**)**             | **Two-cycle oscillation:** all waves jump to left dogleg on iter $k$, then all jump to right dogleg on iter $k+1$.              | During Stage 1 exploration, blend $\rho^{(k+1)} = (1-\eta)\rho^{(k)} + \eta \rho_{\text{new}}$ instead of hard-replacing $\rho$. Turn off EMA in Stage 2 so the MM majorizer touches the true objective at $\rho^{(k)}$.                                                                                                                                                                                           |
| **5. 2-Stage Kinematic Filter** $\to$ **Strangetide Top-**$K$   | **Simulator bottleneck:** calling Strangetide 50 times per aircraft $\times$ 12 aircraft $\times$ 50 waves = 30,000 calls/iter. | Analytic path + grid-cost pre-screen eliminates \~90% of candidates in microseconds; call Strangetide only on top $K=4\text{–}6$ (\~2,500 calls/iter, \~10–15x faster).                                                                                                                                                                                                                                            |
| **6. Progressive Stratified Batching + CRN**                    | **High early iteration cost &amp; gradient noise.**                                                                             | Keep a fixed 50-wave bank (stratified by congestion, wake mix, wind). Use **12 representative waves** during Stage A/early Stage B, expanding to all **50 waves** only in Stage C and Phase 2.                                                                                                                                                                                                                     |
| **7. Nominal Prefix Caching**                                   | **Redundant physics integration** before `t_start`.                                                                             | Cache the unperturbed nominal trajectory from each entry fix (per aircraft type/wind) and start Strangetide integration from the state at `t_start` if your simulator supports state snapshots (otherwise cache the baseline pass).                                                                                                                                                                                |


---

# 6. Recommended Implementation Roadmap &amp; First Experiment

Build incrementally, starting with a minimal, tightly controlled **first experiment** before scaling to a full 50-wave multi-stream TMA benchmark:

1. **Milestone 0 — Minimal Environment &amp; Calibration Waves:**
   - Implement the FAF-frame coordinate wrapper, 1–2 departure keep-out polygons, strict FAF stabilization gate, and the hard wave feasibility checker (§3.2).
   - Start with the minimal geometry for the first experiment: **two entry streams feeding one runway**, with at least **one nominal wave** and **one burst wave that requires delay absorption** (plus small calibration waves for full-candidate filter validation in §3.3).
   - *Check:* Verify that unperturbed direct flights produce separation or FAF-gate failures on the burst wave (confirming genuine delay-absorption pressure) and measure the Stage 1 kinematic pre-screen false-rejection rate on the calibration waves.
2. **Milestone 1 — First Experiment (Two Streams, One Runway, Four-Way Paired Comparison):**
   - Implement the inner sequencer (§3), the two-stage Phase 1 outer loop (§4.1: annealed exploration + fixed-objective MM final stage), and transition-preserving Phase 2 chart extraction (§4.2).
   - Run **four policies on identical waves** (the nominal wave and the delay-absorption burst wave, then a small matched batch of nominal + burst waves):
   1. **Free sequencer (**$\lambda = 0$**)** (unregularized edit grammar baseline).
   2. **Regularized sequencer** (Phase 1 converged trail-formation solution).
   3. **Extracted discrete chart** (Phase 2 chart-bound sequencer, with `turn_in_node` vs. `turn_in_distance` explicitly declared).
   4. **Simple hand-designed merge** (reference human baseline for two streams into one runway).
      - **Metrics &amp; Scoring Hierarchy:**
   5. **Complete chart-only waves first** (primary gate; report incomplete waves and any off-chart interventions separately so failures on hard traffic cannot disguise themselves as fuel/delay gains).
   6. **Paired fuel and delay** (computed across mutually feasible waves), **upper-tail delay** (e.g., p90/p95/max aircraft delay), and **branch count** (structural complexity).
   7. **Corridor reuse (excluding the mandatory final join):** Measure airspace consolidation strictly upstream of the mandatory stabilized final segment, since the action grammar gives every design that shared final join for free.
      - **Robustness &amp; Diagnostic Checks:**
      - **Repeat across search seeds and shifted grid origins** (e.g., half-cell $(x, y)$ offsets) to verify that emergent corridors are not artifacts of a particular random seed or grid alignment.
      - **Treat overtaking lanes and delay fans as hypotheses, not expectations:** Because the concave toll rewards path sharing, a second lane or dedicated delay branch earns its place *only* if it delivers a measurable operational benefit (higher completion rate, lower paired fuel/delay, or reduced upper-tail delay).
      - **Extraction failure diagnostic:** Specifically look for (or test on) **a burst wave that the free sequencer serves, the extracted chart loses, and one identifiable branch restores**—this directly exposes what the extraction/pruning step discarded and validates the replay-gated pruning rule (§4.2).
3. **Milestone 2 — Scale-Up Sweep &amp; Generalization (50-Wave Bank):**
   - Once the minimal two-stream experiment is clean and reproducible, scale to a stratified deterministic bank of 50 waves (light, nominal, and overloaded bursts across mixed wakes and winds) and sweep $\lambda \in \{0, \lambda_{\text{low}}, \lambda_{\text{mid}}, \lambda_{\text{high}}\}$ across both Stage 1 exploration and Stage 2 fixed-objective MM.
   - Verify that the fixed-objective MM final stage decreases (or holds) the exact batch objective monotonically at every iteration.
   - Evaluate the extracted (and optionally polished) Approach B chart on a **held-out test bank** of 50 unseen arrival waves (new random seeds &amp; wind vectors), using the same scoring hierarchy (complete chart-only waves first, then paired fuel/delay, upper-tail delay, branch count, and separate reporting of incomplete waves / off-chart interventions).