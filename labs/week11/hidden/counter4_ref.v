// Hidden reference implementation (never shown to the agent).
module counter4_ref (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    input  wire       up,
    output reg  [3:0] q
);
    always @(posedge clk or negedge rst_n)
        if (!rst_n)  q <= 4'd0;
        else if (en) q <= up ? q + 4'd1 : q - 4'd1;
endmodule
