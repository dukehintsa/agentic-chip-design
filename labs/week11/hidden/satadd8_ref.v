// Hidden reference implementation (never shown to the agent).
module satadd8_ref (
    input  wire signed [7:0] a,
    input  wire signed [7:0] b,
    output reg  signed [7:0] y,
    output reg               ovf
);
    wire signed [8:0] s = a + b;          // 9-bit sum: sign-extended operands
    always @* begin
        ovf = 1'b0;
        y   = s[7:0];
        if (s > 9'sd127)       begin y = 8'sd127;  ovf = 1'b1; end
        else if (s < -9'sd128) begin y = -8'sd128; ovf = 1'b1; end
    end
endmodule
