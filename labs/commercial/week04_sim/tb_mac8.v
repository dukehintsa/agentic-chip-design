// tb_mac8.v -- self-checking testbench for labs/common/rtl/mac8.v (Week 4 commercial variant).
// Course: Agentic Chip Design, labs/commercial/week04_sim. Plain Verilog-2001 so the same file runs on
// VCS, Xcelium, Questa and Icarus Verilog. A behavioural reference model is updated on every clock edge
// and compared with the DUT; random stimulus uses a fixed seed (reproducible), plus directed corner cases
// (reset, clr-over-en priority, signed extremes, 20-bit wrap-around).
// Final line is machine-parsable:  "RESULT: PASS checks=<n> errors=0"  or  "RESULT: FAIL ...".
`timescale 1ns/1ps
module tb_mac8;
    reg clk = 0, rst_n = 0, en = 0, clr = 0;
    reg  signed [7:0]  a = 0, b = 0;
    wire signed [7:0]  a_out, b_out;
    wire signed [19:0] acc;
    reg  signed [19:0] ref_acc;
    reg  signed [7:0]  ref_a, ref_b;
    integer errors = 0, checks = 0, i, seed = 32'h5eed_acd0;

    mac8 dut (.clk(clk), .rst_n(rst_n), .en(en), .clr(clr), .a(a), .b(b),
              .a_out(a_out), .b_out(b_out), .acc(acc));

    always #5 clk = ~clk;                       // 100 MHz

    // reference model (same semantics as the spec in mac8.v)
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin ref_acc <= 0; ref_a <= 0; ref_b <= 0; end
        else begin
            ref_a <= a; ref_b <= b;
            if (clr)     ref_acc <= 0;
            else if (en) ref_acc <= ref_acc + a * b;   // 20-bit signed wrap
        end

    // compare on the falling edge, after the DUT has settled
    always @(negedge clk) begin
        checks = checks + 1;
        if (acc !== ref_acc || a_out !== ref_a || b_out !== ref_b) begin
            errors = errors + 1;
            if (errors <= 10)
                $display("MISMATCH t=%0t acc=%0d exp=%0d a_out=%0d/%0d b_out=%0d/%0d",
                         $time, acc, ref_acc, a_out, ref_a, b_out, ref_b);
        end
    end

    task drive(input e, input c, input signed [7:0] x, input signed [7:0] y);
        begin @(posedge clk); #1; en = e; clr = c; a = x; b = y; end
    endtask

    initial begin
        #12 rst_n = 1;
        // directed: extremes, priority, hold
        drive(1, 0, -128, -128);  drive(1, 0, 127, 127);  drive(1, 0, -128, 127);
        drive(0, 0,   5,    5);   drive(1, 1,  10,  10);  drive(1, 0,  -1,   1);
        // directed: wrap-around of the 20-bit accumulator (16384 * 64 = 2^20)
        drive(0, 1, 0, 0);
        for (i = 0; i < 70; i = i + 1) drive(1, 0, -128, -128);
        // random
        for (i = 0; i < 2000; i = i + 1)
            drive(($random(seed) & 3) != 0, ($random(seed) & 31) == 0, $random(seed), $random(seed));
        // asynchronous reset in the middle of operation
        #2 rst_n = 0; #6 rst_n = 1;
        for (i = 0; i < 50; i = i + 1) drive(1, 0, $random(seed), $random(seed));
        @(negedge clk); @(negedge clk);
        if (errors == 0) $display("RESULT: PASS checks=%0d errors=0", checks);
        else             $display("RESULT: FAIL checks=%0d errors=%0d", checks, errors);
        $finish;
    end
endmodule
