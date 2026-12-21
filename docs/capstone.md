# Final capstone (Week 14): closed-loop multi-layer agentic design flow

**Goal.** Build and demonstrate an agentic system that:

- takes a high-level specification (or a material or device constraint)
- runs a closed loop that spans **at least two abstraction layers** from Part 1
- delivers a **verified PPA report** together with compute and iteration efficiency metrics

## Hard requirements

1. **Local, offline models only.** The demo runs with networking disabled. See [Offline local agents](offline-agents.md); `bash setup/offline_run.sh <cmd>` runs any command in a network-less sandbox.
2. **Deterministic verification.** Every PPA number in the report comes from a tool (simulator, STA, DRC/LVS), never from LLM text. The report generator reads the tool outputs directly.
3. **Baseline.** Compare against a non-LLM baseline with an equal tool-call budget: random search, BO, or a scripted flow.
4. **Governance.** Choose and justify an autonomy level (L2–L4). At least one human sign-off gate is enforced in code (`acd.governance.Policy`).
5. **Traces.** Provide JSONL traces for every reported run, plus success rate over at least 5 seeds.

## Example project ideas

- **Device → cell → block:** an agent picks nanosheet thickness and V<sub>DD</sub> to minimize the energy-delay product of `mac8` at a throughput target. It uses W2 → W3 → W5 → W7 tools.
- **Spec → RTL → GDS:** an agent writes a small accelerator block from a natural-language spec, verifies it, and closes timing and DRC with the W6 flow.
- **SRAM macro closure:** an agent sizes a 6T bitcell with assist for a yield target, then estimates array energy and area.
- **Materials screening:** an agent screens gate dielectrics with DFT plus a surrogate, and propagates EOT and leakage to circuit delay and power.

## Timeline

| Week | Milestone |
|---|---|
| 10 | Proposal (2 pages): spec, layers, tools, baseline, metrics, risks |
| 12 | Check-in: baseline numbers + first agent loop running |
| 14 | 12-minute demo (live, offline) + report (8–10 pages) + repository |

## Rubric (30 points)

| Points | Criterion |
|---|---|
| 8 | Technical depth across ≥ 2 layers; correctness of the physics and EDA |
| 8 | Agent design: tools, planning, memory, governance; failure handling |
| 8 | Evaluation: baseline comparison, success rate, pass@k or convergence, compute per PPA gain |
| 3 | Security and IP: offline operation, prompt-injection resistance, sandboxing |
| 3 | Presentation and reproducibility |
