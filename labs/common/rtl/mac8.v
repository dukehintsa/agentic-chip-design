// mac8 - the course "running design".
// Signed 8x8 multiply-accumulate processing element with a 20-bit accumulator.
// One of these is a single PE of the systolic array studied in Week 7; it is
// verified in Week 4, synthesized in Week 5, placed & routed in Week 6, and
// regenerated / optimized by agents in Weeks 11-12.
//
//   acc <= clr ? 0 : (en ? acc + a*b : acc)      (two's complement, wraps)
//   a_out/b_out forward the operands to neighbouring PEs (systolic dataflow)
module mac8 (
    input  wire               clk,
    input  wire               rst_n,   // async active-low reset
    input  wire               en,      // accumulate enable
    input  wire               clr,     // synchronous clear (has priority over en)
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output reg  signed [7:0]  a_out,
    output reg  signed [7:0]  b_out,
    output reg  signed [19:0] acc
);
    wire signed [15:0] prod = a * b;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            acc   <= 20'sd0;
            a_out <= 8'sd0;
            b_out <= 8'sd0;
        end else begin
            a_out <= a;
            b_out <= b;
            if (clr)
                acc <= 20'sd0;
            else if (en)
                acc <= acc + {{4{prod[15]}}, prod};
        end
    end
endmodule
