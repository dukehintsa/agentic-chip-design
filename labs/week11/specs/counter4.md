# counter4 — 4-bit up/down counter with enable

Write a synthesizable Verilog-2001 module with exactly this interface:

```verilog
module counter4 (
    input  wire       clk,
    input  wire       rst_n,   // asynchronous, active-low reset
    input  wire       en,      // count enable
    input  wire       up,      // 1 = count up, 0 = count down
    output reg  [3:0] q
);
```

Behaviour:

- When `rst_n` is 0, `q` becomes 0 immediately (asynchronous reset, not waiting for a clock edge).
- Otherwise, on every rising edge of `clk`:
  - if `en` is 1 and `up` is 1, `q` increments by 1 (15 wraps to 0);
  - if `en` is 1 and `up` is 0, `q` decrements by 1 (0 wraps to 15);
  - if `en` is 0, `q` holds its value.
