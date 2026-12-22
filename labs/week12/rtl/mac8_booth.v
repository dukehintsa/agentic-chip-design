// mac8_booth - Week 12 RTL variant "booth": same interface and cycle behaviour as
// labs/common/rtl/mac8.v, but the product comes from the hand-structured radix-4 Booth
// multiplier of Week 4 (labs/week04/rtl/mul8_booth.v, proven equivalent to a*b there).
// Compile together with that file.
module mac8_booth (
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
    wire signed [15:0] prod;
    mul8_booth u_mul (.a(a), .b(b), .p(prod));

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
