# fifo4 — 4-entry synchronous FIFO

Write a synthesizable Verilog-2001 module with exactly this interface:

```verilog
module fifo4 (
    input  wire       clk,
    input  wire       rst_n,   // asynchronous, active-low reset
    input  wire       wr_en,
    input  wire       rd_en,
    input  wire [7:0] din,
    output reg  [7:0] dout,
    output wire       full,
    output wire       empty,
    output reg  [2:0] count    // number of stored entries, 0..4
);
```

Behaviour (first-in, first-out, depth 4, 8-bit entries):

- When `rst_n` is 0: the FIFO becomes empty immediately (`count` = 0) and `dout` = 0 (asynchronous reset).
- `full` = 1 exactly when `count` == 4; `empty` = 1 exactly when `count` == 0 (combinational from `count`).
- On each rising edge of `clk`, using the values of `full`/`empty` BEFORE the edge:
  - a write happens if `wr_en` = 1 and the FIFO is not full: `din` is stored at the tail;
  - a read happens if `rd_en` = 1 and the FIFO is not empty: the oldest entry is removed and copied
    into the register `dout`;
  - a write and a read can both happen in the same cycle (count stays the same);
  - a write while full is ignored; a read while empty is ignored.
- `dout` only changes on a read (or reset); otherwise it holds the last value read.
