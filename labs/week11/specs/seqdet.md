# seqdet — "101" sequence detector (finite-state machine)

Write a synthesizable Verilog-2001 module with exactly this interface:

```verilog
module seqdet (
    input  wire clk,
    input  wire rst_n,   // asynchronous, active-low reset
    input  wire din,     // serial input bit, sampled on the rising edge of clk
    output reg  det      // registered detection flag
);
```

Behaviour:

- The circuit watches the bit stream on `din`, one bit per rising clock edge, for the pattern
  1, 0, 1 (oldest bit first).
- Overlapping patterns count: the stream 1,0,1,0,1 contains two detections.
- `det` is a registered output. At a rising edge where the bit being sampled completes the
  pattern (i.e. the previous two sampled bits were 1 then 0 and the current `din` is 1),
  `det` becomes 1; at every other rising edge `det` becomes 0. So `det` is high for exactly one
  clock cycle, starting just after the edge that sampled the final 1.
- When `rst_n` is 0: `det` becomes 0 immediately (asynchronous reset) and the detector forgets all
  previously sampled bits.
- Use a finite-state machine with 3 states (seen nothing useful / seen "1" / seen "10").
