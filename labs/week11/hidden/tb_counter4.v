// HIDDEN self-checking testbench for counter4 (Week 11). The agent never sees this file;
// it only receives the compact summary produced by labs/week11/rtlagent.py:simulate().
// Conventions shared by all Week 11 testbenches (and by labs/week04/tb/tb_mac8.v):
//   inputs change on the falling edge, outputs are checked on the falling edge;
//   "MISMATCH ..." lines (first 8), last line "TB RESULT: PASS|FAIL errors=.. checks=..";
//   plusargs +seed=<n> +vcd=<file>; exp_* registers hold the model's expected outputs.
`timescale 1ns/1ps
module tb_counter4;
    reg clk = 1'b0, rst_n = 1'b0, en = 1'b0, up = 1'b0;
    wire [3:0] q;
    reg  [3:0] exp_q = 4'd0;

    counter4 dut (.clk(clk), .rst_n(rst_n), .en(en), .up(up), .q(q));
    always #5 clk = ~clk;

    // reference model (from the spec)
    always @(posedge clk or negedge rst_n)
        if (!rst_n)  exp_q <= 4'd0;
        else if (en) exp_q <= up ? exp_q + 4'd1 : exp_q - 4'd1;

    integer seed = 1, errors = 0, checks = 0, cycle = 0, i, r;
    reg [1023:0] vcd;
    task check;
        begin
            checks = checks + 1;
            if (q !== exp_q) begin
                errors = errors + 1;
                if (errors <= 8)
                    $display("MISMATCH t=%0dns cycle=%0d q=%0d (exp %0d) | inputs at last posedge: rst_n=%b en=%b up=%b",
                             $time, cycle, q, exp_q, rst_n, en, up);
            end
        end
    endtask
    task drive(input rn, input e, input u);
        begin
            @(negedge clk); check;
            rst_n = rn; en = e; up = u; cycle = cycle + 1;
        end
    endtask

    initial begin
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("vcd=%s", vcd)) vcd = "tb_counter4.vcd";
        $dumpfile(vcd); $dumpvars(0, tb_counter4);
        repeat (2) @(negedge clk);
        rst_n = 1'b1;
        for (i = 0; i < 18; i = i + 1) drive(1, 1, 1);   // count up through the 15 -> 0 wrap
        for (i = 0; i < 4; i = i + 1)  drive(1, 0, 1);   // hold
        for (i = 0; i < 20; i = i + 1) drive(1, 1, 0);   // count down through 0 -> 15
        // asynchronous reset between clock edges
        #2 rst_n = 1'b0; #1;
        checks = checks + 1;
        if (q !== 4'd0) begin
            errors = errors + 1;
            $display("MISMATCH t=%0dns cycle=%0d q=%0d (exp 0) | async reset: rst_n fell between clock edges, q must clear immediately",
                     $time, cycle, q);
        end
        @(negedge clk) rst_n = 1'b1;
        for (i = 0; i < 300; i = i + 1) begin           // constrained random
            r = $random(seed) & 32'h7fffffff;
            drive((r % 50) != 0, (r / 50) % 10 < 7, (r / 500) % 2);
        end
        drive(1, 0, 0);
        $display("TB RESULT: %0s errors=%0d checks=%0d cycles=%0d", errors ? "FAIL" : "PASS", errors, checks, cycle);
        $finish;
    end
    initial begin #1_000_000; $display("TB RESULT: FAIL (timeout) errors=1 checks=0 cycles=0"); $finish; end
endmodule
