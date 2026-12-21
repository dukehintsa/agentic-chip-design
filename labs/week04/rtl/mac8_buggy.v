// mac8_buggy.v - three deliberately broken variants of labs/common/rtl/mac8.v
// for the Week 4 bug-injection exercise. Same module name and ports as mac8,
// so the testbench and formal wrapper are reused unchanged. Select with
//   iverilog -DBUG_SEXT | -DBUG_PRIO | -DBUG_FWD      (default: BUG_SEXT)
//
//   BUG_SEXT  product zero-extended instead of sign-extended into the 20-bit acc
//   BUG_PRIO  en checked before clr (clear loses priority when en=clr=1)
//   BUG_FWD   operand forwarding gated by en (breaks the systolic dataflow)
`ifndef BUG_PRIO
`ifndef BUG_FWD
`ifndef BUG_SEXT
`define BUG_SEXT
`endif
`endif
`endif
module mac8 (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               en,
    input  wire               clr,
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output reg  signed [7:0]  a_out,
    output reg  signed [7:0]  b_out,
    output reg  signed [19:0] acc
);
    wire signed [15:0] prod = a * b;
`ifdef BUG_SEXT
    wire signed [19:0] addend = {4'b0000, prod};          // BUG: should replicate prod[15]
`else
    wire signed [19:0] addend = {{4{prod[15]}}, prod};
`endif

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            acc   <= 20'sd0;
            a_out <= 8'sd0;
            b_out <= 8'sd0;
        end else begin
`ifdef BUG_FWD
            if (en) begin                                  // BUG: forwarding must be unconditional
                a_out <= a;
                b_out <= b;
            end
`else
            a_out <= a;
            b_out <= b;
`endif
`ifdef BUG_PRIO
            if (en)                                        // BUG: clr must win over en
                acc <= acc + addend;
            else if (clr)
                acc <= 20'sd0;
`else
            if (clr)
                acc <= 20'sd0;
            else if (en)
                acc <= acc + addend;
`endif
        end
    end
endmodule
