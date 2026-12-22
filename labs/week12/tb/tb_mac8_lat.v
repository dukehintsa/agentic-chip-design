// tb_mac8_lat.v - lock-step equivalence-modulo-latency testbench (Week 12).
//
// The golden design is the Week 4-verified labs/common/rtl/mac8.v. The DUT is any variant
// with the same ports (module name set with -DDUT=<name>) whose acc output lags the golden
// acc by LAT cycles (-DLAT=<n>, default 0); a_out/b_out must match with no extra lag.
// Both designs get identical constrained-random stimulus (incl. clr/en mixes, operand
// corners and asynchronous resets). Last line: "TB RESULT: PASS|FAIL errors=.. checks=..".
`timescale 1ns/1ps
`ifndef DUT
 `define DUT mac8_p2
`endif
`ifndef LAT
 `define LAT 0
`endif
module tb_mac8_lat;
    reg clk = 1'b0, rst_n = 1'b0, en = 1'b0, clr = 1'b0;
    reg signed [7:0] a = 0, b = 0;
    wire signed [7:0]  ga, gb, da, db;
    wire signed [19:0] gacc, dacc;

    mac8   gold (.clk(clk), .rst_n(rst_n), .en(en), .clr(clr), .a(a), .b(b),
                 .a_out(ga), .b_out(gb), .acc(gacc));
    `DUT   dut  (.clk(clk), .rst_n(rst_n), .en(en), .clr(clr), .a(a), .b(b),
                 .a_out(da), .b_out(db), .acc(dacc));

    always #5 clk = ~clk;

    // history of golden acc values, one entry per posedge; hist[0] = most recent
    reg signed [19:0] hist [0:7];
    integer k;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) for (k = 0; k < 8; k = k + 1) hist[k] <= 20'sd0;
        else begin
            for (k = 7; k > 0; k = k - 1) hist[k] <= hist[k-1];
            hist[0] <= gacc;            // value of gacc *before* this edge updates it
        end

    localparam integer HI = (`LAT == 0) ? 0 : `LAT - 1;
    wire signed [19:0] expected = (`LAT == 0) ? gacc : hist[HI];
    integer seed = 1, seed0 = 1, n = 3000, i, errors = 0, checks = 0, r;
    task step;
        begin
            @(negedge clk);
            // after posedge: gacc is the new golden value; dacc must equal the golden value
            // from LAT edges earlier (hist[LAT-1] holds gacc as it was LAT-1 edges ago)
            checks = checks + 1;
            if (expected !== dacc || ga !== da || gb !== db) begin
                errors = errors + 1;
                if (errors <= 5)
                    $display("MISMATCH t=%0t dut acc=%0d expected %0d (a_out %0d/%0d b_out %0d/%0d)",
                             $time, dacc, expected, da, ga, db, gb);
            end
            r = $random(seed);
            en  = (r[3:0] != 0);                 // ~94% enabled
            clr = (r[9:5] == 0);                 // ~3% clear
            case (r[12:10])
                0: a = -8'sd128; 1: a = 8'sd127; default: a = $random(seed);
            endcase
            case (r[15:13])
                0: b = -8'sd128; 1: b = -8'sd1; default: b = $random(seed);
            endcase
        end
    endtask

    initial begin
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        seed0 = seed;
        if (!$value$plusargs("n=%d", n)) n = 3000;
        repeat (2) @(negedge clk);
        rst_n = 1'b1;
        for (i = 0; i < n; i = i + 1) begin
            step;
            if (i == n / 2) begin                // asynchronous reset in mid-cycle
                #2 rst_n = 1'b0; #1 rst_n = 1'b1;
            end
        end
        $display("TB RESULT: %s errors=%0d checks=%0d lat=%0d seed=%0d",
                 errors == 0 ? "PASS" : "FAIL", errors, checks, `LAT, seed0);
        $finish;
    end
endmodule
