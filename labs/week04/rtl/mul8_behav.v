// mul8_behav.v - behavioural signed 8x8 multiplier (the "golden" reference).
module mul8_behav (
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output wire signed [15:0] p
);
    assign p = a * b;
endmodule
