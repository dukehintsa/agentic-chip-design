# shift8 — 8-bit shift register with parallel load

Write a synthesizable Verilog-2001 module with exactly this interface:

```verilog
module shift8 (
    input  wire       clk,
    input  wire       rst_n,   // asynchronous, active-low reset
    input  wire       load,    // parallel load (has priority over shift)
    input  wire       shift,   // shift enable
    input  wire [7:0] d,       // parallel data in
    input  wire       sin,     // serial data in
    output reg  [7:0] q,
    output wire       sout     // serial data out
);
```

Behaviour:

- When `rst_n` is 0, `q` becomes 8'b0 immediately (asynchronous reset).
- Otherwise, on every rising edge of `clk`:
  - if `load` is 1, `q` takes the value of `d` (load wins even if `shift` is also 1);
  - else if `shift` is 1, `q` shifts LEFT by one position and `sin` enters the least significant
    bit: new `q` = {old q[6:0], sin};
  - else `q` holds.
- `sout` is always equal to the current most significant bit `q[7]` (combinational, no extra register).
