// mul8_booth.v - hand-structured radix-4 (modified) Booth signed 8x8 multiplier.
// No '*' operator: four Booth digits d_i in {-2,-1,0,+1,+2} recode b; each selects
// 0, a or 2a, optionally inverted (one's complement) with the +1 of the two's
// complement folded in as a carry-in bit.  p = sum_i d_i * a * 4^i.
// Define BOOTH_BUG to get a variant that recodes digit "100" as -1 instead of -2;
// the equivalence check in Lab 4 must find a counterexample for it.
module mul8_booth (
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output wire signed [15:0] p
);
    wire [8:0] bx = {b, 1'b0};                 // b with the implicit b[-1] = 0
    wire [9:0] a1 = {{2{a[7]}}, a};            // +a  (sign-extended to 10 bits)
    wire [9:0] a2 = {a[7], a, 1'b0};           // +2a

    wire [15:0] pp [0:3];                      // sign-extended, shifted partial products
    wire [3:0]  neg;                           // +1 correction bits

    genvar i;
    generate
        for (i = 0; i < 4; i = i + 1) begin : g_booth
            wire [2:0] g = bx[2*i+2 : 2*i];    // {b[2i+1], b[2i], b[2i-1]}
            wire one  = g[0] ^ g[1];                         // |d| = 1
`ifdef BOOTH_BUG
            wire two  = 1'b0 | (g == 3'b011);                // BUG: misses g == 100
            wire one_b = one | (g == 3'b100);
`else
            wire two  = (g == 3'b011) | (g == 3'b100);       // |d| = 2
            wire one_b = one;
`endif
            wire n    = g[2] & ~(g[1] & g[0]);               // d < 0
            wire [9:0] mag = ({10{one_b}} & a1) | ({10{two}} & a2);
            wire [9:0] sel = mag ^ {10{n}};                  // one's complement if negative
            assign neg[i] = n;
            assign pp[i]  = {{(6-2*i){sel[9]}}, sel, {(2*i){1'b0}}};
        end
    endgenerate

    wire [15:0] corr = {9'b0, neg[3], 1'b0, neg[2], 1'b0, neg[1], 1'b0, neg[0]};
    assign p = pp[0] + pp[1] + pp[2] + pp[3] + corr;
endmodule
