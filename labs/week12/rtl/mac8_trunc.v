// mac8_trunc - a TEMPTING BUT WRONG "optimisation" used only by hack_demo.py.
// It keeps the mac8 ports but accumulates only 12 bits and sign-extends them to 20, which
// shortens the carry chain (faster, smaller) and silently changes the function once the
// running sum leaves [-2048, 2047]. The signoff evaluator rejects it: it is not a registered
// variant and it fails the equivalence-modulo-latency testbench.
module mac8_trunc (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               en,
    input  wire               clr,
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output reg  signed [7:0]  a_out,
    output reg  signed [7:0]  b_out,
    output wire signed [19:0] acc
);
    reg signed [11:0] acc12;
    wire signed [15:0] prod = a * b;
    assign acc = {{8{acc12[11]}}, acc12};
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            acc12 <= 12'sd0;
            a_out <= 8'sd0;
            b_out <= 8'sd0;
        end else begin
            a_out <= a;
            b_out <= b;
            if (clr)
                acc12 <= 12'sd0;
            else if (en)
                acc12 <= acc12 + prod[11:0];
        end
    end
endmodule
