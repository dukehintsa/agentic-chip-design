# mac8 — signed multiply-accumulate processing element

Write a synthesizable Verilog-2001 module with exactly this interface:

```verilog
module mac8 (
    input  wire               clk,
    input  wire               rst_n,   // asynchronous, active-low reset
    input  wire               en,      // accumulate enable
    input  wire               clr,     // synchronous clear
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output reg  signed [7:0]  a_out,
    output reg  signed [7:0]  b_out,
    output reg  signed [19:0] acc
);
```

Behaviour (all numbers are two's complement):

- When `rst_n` is 0: `acc`, `a_out` and `b_out` become 0 immediately (asynchronous reset).
- Otherwise, on every rising edge of `clk`:
  - `a_out` takes the value of `a` and `b_out` takes the value of `b` (every cycle,
    regardless of `en` and `clr`; this forwards operands to the neighbouring cell);
  - if `clr` is 1, `acc` becomes 0 (`clr` has priority over `en`);
  - else if `en` is 1, `acc` becomes acc + a*b, where a*b is the full 16-bit signed product,
    sign-extended to 20 bits; the 20-bit sum wraps around on overflow (no saturation);
  - else `acc` holds.
