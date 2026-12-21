// mac8_props.sv - formal property wrapper for mac8 (Week 4).
// Read with `read_verilog -formal -sv` in Yosys. Uses immediate assertions in a
// clocked always block plus $past(), the subset that open-source Yosys supports
// without SymbiYosys/Verific. Each assert is the hand-expanded form of an SVA
// concurrent property, shown in the comment above it.
module mac8_props (
    input wire              clk,
    input wire              rst_n,
    input wire              en,
    input wire              clr,
    input wire signed [7:0] a,
    input wire signed [7:0] b
);
    wire signed [7:0]  a_out, b_out;
    wire signed [19:0] acc;

    mac8 dut (.clk(clk), .rst_n(rst_n), .en(en), .clr(clr), .a(a), .b(b),
              .a_out(a_out), .b_out(b_out), .acc(acc));

    // $past() is meaningless in the first cycle: guard with past_valid
    reg past_valid = 1'b0;
    always @(posedge clk) past_valid <= 1'b1;

    // start the proof in reset
    initial assume (!rst_n);

    // previous-cycle product, i.e. $past(a*b) (a helper register, not part of the DUT)
    reg signed [15:0] prod_past = 16'sd0;
    always @(posedge clk) prod_past <= a * b;

    always @(posedge clk) begin
        // "active": this cycle and the previous one were out of reset
        if (past_valid && rst_n && $past(rst_n)) begin
            // P1  clr |=> acc == 0
            if ($past(clr)) p1_clr: assert (acc == 20'sd0);
            // P2  1 |=> a_out == $past(a) && b_out == $past(b)
            p2_fwd: assert (a_out == $past(a) && b_out == $past(b));
            // P3  !clr && !en |=> $stable(acc)
            if (!$past(clr) && !$past(en)) p3_hold: assert (acc == $past(acc));
            // P4  !clr && en |=> acc == $past(acc) + sext($past(a)*$past(b))
            if (!$past(clr) && $past(en))
                p4_acc: assert (acc == $past(acc) + {{4{prod_past[15]}}, prod_past});
        end
        // P5  reset value (checked whenever rst_n is low at a clock edge)
        if (!rst_n) p5_rst: assert (acc == 0 && a_out == 0 && b_out == 0);
    end
endmodule
