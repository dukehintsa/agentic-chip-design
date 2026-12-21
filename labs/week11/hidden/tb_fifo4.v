// HIDDEN self-checking testbench for fifo4 (Week 11). See tb_counter4.v for conventions.
`timescale 1ns/1ps
module tb_fifo4;
    reg  clk = 1'b0, rst_n = 1'b0, wr_en = 1'b0, rd_en = 1'b0;
    reg  [7:0] din = 8'd0;
    wire [7:0] dout;
    wire       full, empty;
    wire [2:0] count;

    fifo4 dut (.clk(clk), .rst_n(rst_n), .wr_en(wr_en), .rd_en(rd_en), .din(din),
               .dout(dout), .full(full), .empty(empty), .count(count));
    always #5 clk = ~clk;

    // reference model: circular buffer with explicit occupancy
    reg [7:0] m [0:3];
    reg [7:0] exp_dout = 8'd0;
    reg [2:0] exp_count = 3'd0;
    reg [1:0] mw = 2'd0, mr = 2'd0;
    wire      exp_full  = (exp_count == 3'd4);
    wire      exp_empty = (exp_count == 3'd0);
    reg       w, rd;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin mw <= 0; mr <= 0; exp_count <= 0; exp_dout <= 0; end
        else begin
            w  = wr_en && !exp_full;           // decisions use the occupancy BEFORE the edge
            rd = rd_en && !exp_empty;
            if (w)  begin m[mw] <= din; mw <= mw + 2'd1; end
            if (rd) begin exp_dout <= m[mr]; mr <= mr + 2'd1; end
            exp_count <= exp_count + w - rd;
        end

    integer seed = 1, errors = 0, checks = 0, cycle = 0, i, r, pw;
    reg [1023:0] vcd;
    task check;
        begin
            checks = checks + 1;
            if (dout !== exp_dout || count !== exp_count || full !== exp_full || empty !== exp_empty) begin
                errors = errors + 1;
                if (errors <= 8)
                    $display("MISMATCH t=%0dns cycle=%0d dout=%0d (exp %0d) count=%0d (exp %0d) full=%b (exp %b) empty=%b (exp %b) | inputs at last posedge: rst_n=%b wr_en=%b rd_en=%b din=%0d",
                             $time, cycle, dout, exp_dout, count, exp_count, full, exp_full, empty, exp_empty,
                             rst_n, wr_en, rd_en, din);
            end
        end
    endtask
    task drive(input rn, input wr, input rdd, input [7:0] dd);
        begin
            @(negedge clk); check;
            rst_n = rn; wr_en = wr; rd_en = rdd; din = dd; cycle = cycle + 1;
        end
    endtask

    initial begin
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("vcd=%s", vcd)) vcd = "tb_fifo4.vcd";
        $dumpfile(vcd); $dumpvars(0, tb_fifo4);
        repeat (2) @(negedge clk);
        rst_n = 1'b1;
        for (i = 0; i < 5; i = i + 1) drive(1, 1, 0, 8'd10 + i);   // fill, 5th write dropped (full)
        drive(1, 1, 1, 8'd99);                                     // full: read happens, write dropped
        for (i = 0; i < 5; i = i + 1) drive(1, 0, 1, 8'd0);        // drain, 5th read ignored (empty)
        drive(1, 1, 1, 8'd77);                                     // empty: write happens, read ignored
        drive(1, 1, 1, 8'd78);                                     // simultaneous read+write
        drive(1, 0, 0, 8'd0);
        for (i = 0; i < 600; i = i + 1) begin                      // random, biased in phases
            r = $random(seed) & 32'h7fffffff;
            pw = (i / 100) % 3 == 0 ? 75 : ((i / 100) % 3 == 1 ? 25 : 50);
            drive((r % 200) != 0, (r / 200) % 100 < pw, (r / 20000) % 100 < 100 - pw, $random(seed));
        end
        drive(1, 0, 0, 8'd0);
        $display("TB RESULT: %0s errors=%0d checks=%0d cycles=%0d", errors ? "FAIL" : "PASS", errors, checks, cycle);
        $finish;
    end
    initial begin #1_000_000; $display("TB RESULT: FAIL (timeout) errors=1 checks=0 cycles=0"); $finish; end
endmodule
