// Hidden reference implementation (never shown to the agent).
module shift8_ref (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       load,
    input  wire       shift,
    input  wire [7:0] d,
    input  wire       sin,
    output reg  [7:0] q,
    output wire       sout
);
    assign sout = q[7];
    always @(posedge clk or negedge rst_n)
        if (!rst_n)     q <= 8'd0;
        else if (load)  q <= d;
        else if (shift) q <= {q[6:0], sin};
endmodule
