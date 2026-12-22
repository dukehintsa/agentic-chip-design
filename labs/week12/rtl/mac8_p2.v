// mac8_p2 - Week 12 RTL variant "pipe2": a 2-stage pipelined mac8.
//
//   stage 1:  prod_q <= a*b;  en_q <= en;  clr_q <= clr      (multiplier ends in a register)
//   stage 2:  acc <= clr_q ? 0 : (en_q ? acc + prod_q : acc) (accumulator adder only)
//
// Same ports as mac8. a_out/b_out keep their 1-cycle forwarding latency (the systolic
// dataflow of Week 7 depends on it), but acc now appears ONE CYCLE LATER than in mac8:
//   acc_p2(t+1) == acc_mac8(t)     ("equivalent modulo latency"; checked by tb/tb_mac8_lat.v)
// The extra cost is 18 flip-flops (16-bit product + en_q + clr_q).
module mac8_p2 (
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
    reg signed [15:0] prod_q;
    reg               en_q, clr_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            prod_q <= 16'sd0;
            en_q   <= 1'b0;
            clr_q  <= 1'b0;
            acc    <= 20'sd0;
            a_out  <= 8'sd0;
            b_out  <= 8'sd0;
        end else begin
            a_out  <= a;
            b_out  <= b;
            prod_q <= a * b;
            en_q   <= en;
            clr_q  <= clr;
            if (clr_q)
                acc <= 20'sd0;
            else if (en_q)
                acc <= acc + {{4{prod_q[15]}}, prod_q};
        end
    end
endmodule
