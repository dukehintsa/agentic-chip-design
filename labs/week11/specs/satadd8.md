# satadd8 — signed 8-bit saturating adder

Write a synthesizable, purely combinational Verilog-2001 module with exactly this interface:

```verilog
module satadd8 (
    input  wire signed [7:0] a,
    input  wire signed [7:0] b,
    output reg  signed [7:0] y,
    output reg               ovf
);
```

Behaviour (a, b, y are two's-complement numbers in [-128, 127]):

- Let s = a + b computed exactly (the true sum lies in [-256, 254]).
- If s > 127, then y = 127 and ovf = 1.
- If s < -128, then y = -128 and ovf = 1.
- Otherwise y = s and ovf = 0.

There is no clock. Outputs depend only on the current inputs.
