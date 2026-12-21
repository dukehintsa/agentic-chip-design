// HIDDEN self-checking testbench for seqdet (Week 11). See tb_counter4.v for conventions.
`timescale 1ns/1ps
module tb_seqdet;
    reg  clk = 1'b0, rst_n = 1'b0, din = 1'b0;
    wire det;
    reg  exp_det = 1'b0;
    reg  [1:0] hist = 2'b00;                 // last two sampled bits since reset

    seqdet dut (.clk(clk), .rst_n(rst_n), .din(din), .det(det));
    always #5 clk = ~clk;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin hist <= 2'b00; exp_det <= 1'b0; end
        else begin
            exp_det <= ({hist, din} == 3'b101);
            hist    <= {hist[0], din};
        end

    integer seed = 1, errors = 0, checks = 0, cycle = 0, i, r, ndet = 0;
    reg [1023:0] vcd;
    reg [31:0] pat;
    task check;
        begin
            checks = checks + 1;
            if (exp_det) ndet = ndet + 1;
            if (det !== exp_det) begin
                errors = errors + 1;
                if (errors <= 8)
                    $display("MISMATCH t=%0dns cycle=%0d det=%b (exp %b) | last bits sampled (oldest first): %b%b%b rst_n=%b",
                             $time, cycle, det, exp_det, hist_prev2, hist_prev1, din_prev, rst_n);
            end
        end
    endtask
    // remember the bits that were sampled, for the message
    reg hist_prev2 = 0, hist_prev1 = 0, din_prev = 0;
    always @(posedge clk) begin hist_prev2 <= hist[1]; hist_prev1 <= hist[0]; din_prev <= din; end
    task drive(input rn, input dd);
        begin
            @(negedge clk); check;
            rst_n = rn; din = dd; cycle = cycle + 1;
        end
    endtask

    initial begin
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("vcd=%s", vcd)) vcd = "tb_seqdet.vcd";
        $dumpfile(vcd); $dumpvars(0, tb_seqdet);
        repeat (2) @(negedge clk);
        rst_n = 1'b1;
        // directed: 1 0 1 0 1 1 0 1 0 0 1 0 1  (overlapping and non-overlapping hits)
        pat = 32'b1010110100101;
        for (i = 12; i >= 0; i = i - 1) drive(1, pat[i]);
        @(negedge clk); check;              // det = 1 here (pattern just completed)
        #2 rst_n = 1'b0; #1;                // asynchronous reset while det is high
        checks = checks + 1;
        if (det !== 1'b0) begin
            errors = errors + 1;
            $display("MISMATCH t=%0dns cycle=%0d det=%b (exp 0) | async reset: rst_n fell between clock edges, det must clear immediately",
                     $time, cycle, det);
        end
        @(negedge clk) rst_n = 1'b1;
        drive(1, 1); drive(1, 0); drive(0, 1); drive(1, 1); drive(1, 0); drive(1, 1); // reset mid-pattern
        for (i = 0; i < 500; i = i + 1) begin
            r = $random(seed) & 32'h7fffffff;
            drive((r % 100) != 0, (r / 100) % 2);
        end
        drive(1, 0); drive(1, 0);
        $display("TB RESULT: %0s errors=%0d checks=%0d cycles=%0d detections=%0d", errors ? "FAIL" : "PASS",
                 errors, checks, cycle, ndet);
        $finish;
    end
    initial begin #1_000_000; $display("TB RESULT: FAIL (timeout) errors=1 checks=0 cycles=0"); $finish; end
endmodule
