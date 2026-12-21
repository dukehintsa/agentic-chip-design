// HIDDEN self-checking testbench for shift8 (Week 11). See tb_counter4.v for conventions.
`timescale 1ns/1ps
module tb_shift8;
    reg clk = 1'b0, rst_n = 1'b0, load = 1'b0, shift = 1'b0, sin = 1'b0;
    reg  [7:0] d = 8'd0;
    wire [7:0] q;
    wire       sout;
    reg  [7:0] exp_q = 8'd0;
    wire       exp_sout = exp_q[7];

    shift8 dut (.clk(clk), .rst_n(rst_n), .load(load), .shift(shift), .d(d), .sin(sin),
                .q(q), .sout(sout));
    always #5 clk = ~clk;

    always @(posedge clk or negedge rst_n)
        if (!rst_n)     exp_q <= 8'd0;
        else if (load)  exp_q <= d;
        else if (shift) exp_q <= {exp_q[6:0], sin};

    integer seed = 1, errors = 0, checks = 0, cycle = 0, i, r;
    reg [1023:0] vcd;
    task check;
        begin
            checks = checks + 1;
            if (q !== exp_q || sout !== exp_sout) begin
                errors = errors + 1;
                if (errors <= 8)
                    $display("MISMATCH t=%0dns cycle=%0d q=8'b%b (exp 8'b%b) sout=%b (exp %b) | inputs at last posedge: rst_n=%b load=%b shift=%b d=8'b%b sin=%b",
                             $time, cycle, q, exp_q, sout, exp_sout, rst_n, load, shift, d, sin);
            end
        end
    endtask
    task drive(input rn, input l, input s, input [7:0] dd, input si);
        begin
            @(negedge clk); check;
            rst_n = rn; load = l; shift = s; d = dd; sin = si; cycle = cycle + 1;
        end
    endtask

    initial begin
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("vcd=%s", vcd)) vcd = "tb_shift8.vcd";
        $dumpfile(vcd); $dumpvars(0, tb_shift8);
        repeat (2) @(negedge clk);
        rst_n = 1'b1;
        drive(1, 1, 0, 8'b1010_0011, 0);                     // load
        for (i = 0; i < 9; i = i + 1) drive(1, 0, 1, 8'hFF, i % 2);  // shift out, sin alternates
        drive(1, 1, 1, 8'h5A, 1);                            // load beats shift
        drive(1, 0, 0, 8'h00, 1);                            // hold
        #2 rst_n = 1'b0; #1;                                 // async reset between edges
        checks = checks + 1;
        if (q !== 8'd0) begin
            errors = errors + 1;
            $display("MISMATCH t=%0dns cycle=%0d q=8'b%b (exp 8'b00000000) | async reset: rst_n fell between clock edges, q must clear immediately",
                     $time, cycle, q);
        end
        @(negedge clk) rst_n = 1'b1;
        for (i = 0; i < 400; i = i + 1) begin
            r = $random(seed) & 32'h7fffffff;
            drive((r % 64) != 0, (r / 64) % 10 < 2, (r / 640) % 10 < 7, $random(seed), (r / 6400) % 2);
        end
        drive(1, 0, 0, 8'd0, 0);
        $display("TB RESULT: %0s errors=%0d checks=%0d cycles=%0d", errors ? "FAIL" : "PASS", errors, checks, cycle);
        $finish;
    end
    initial begin #1_000_000; $display("TB RESULT: FAIL (timeout) errors=1 checks=0 cycles=0"); $finish; end
endmodule
