// tb_mac8.v - self-checking, constrained-random testbench for mac8 (Week 4).
//
//   * reference model (cycle-accurate, written independently of the DUT)
//   * scoreboard: every DUT output compared with the model every cycle
//   * phases: directed -> constrained random -> coverage-directed (biased) random
//   * functional coverage bins counted in plain Verilog (Icarus 10 has no covergroups)
//   * deterministic: all randomness comes from $random(seed), seed = +seed=<n>
//
// Plusargs: +seed=<int> (default 1)  +vcd=<file> (default tb_mac8.vcd)
//           +nrand=<cycles> (default 2000)  +nbias=<cycles> (default 200)
//           +nodirected (skip phase 0, to see what random stimulus alone finds)
// Last line printed is "TB RESULT: PASS ..." or "TB RESULT: FAIL ...".
`timescale 1ns/1ps
module tb_mac8;
    // ------------------------------------------------------------ DUT
    reg               clk = 1'b0, rst_n = 1'b0, en = 1'b0, clr = 1'b0;
    reg  signed [7:0] a = 8'sd0, b = 8'sd0;
    wire signed [7:0]  a_out, b_out;
    wire signed [19:0] acc;

    mac8 dut (.clk(clk), .rst_n(rst_n), .en(en), .clr(clr), .a(a), .b(b),
              .a_out(a_out), .b_out(b_out), .acc(acc));

    always #5 clk = ~clk;                       // 100 MHz, posedges at 5, 15, 25 ns ...

    // ------------------------------------------------- reference model
    // Written from the spec, not copied from the RTL: integer arithmetic, then
    // an explicit wrap to 20-bit two's complement.
    integer m_acc = 0;                          // model accumulator, kept in [-2^19, 2^19)
    integer m_a = 0, m_b = 0;
    integer full;                               // un-wrapped sum (for overflow coverage)
    integer cov_ovf_pos = 0, cov_ovf_neg = 0;

    function integer wrap20(input integer x);
        integer y;
        begin
            y = x % 1048576;                    // 2^20
            if (y < 0) y = y + 1048576;
            if (y >= 524288) y = y - 1048576;   // back to signed range
            wrap20 = y;
        end
    endfunction

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            m_acc = 0; m_a = 0; m_b = 0;
        end else begin
            m_a = a; m_b = b;
            if (clr) m_acc = 0;
            else if (en) begin
                full = m_acc + a * b;
                if (full >  524287) cov_ovf_pos = cov_ovf_pos + 1;
                if (full < -524288) cov_ovf_neg = cov_ovf_neg + 1;
                m_acc = wrap20(full);
            end
        end
    end

    // ------------------------------------------------------ scoreboard
    integer errors = 0, checks = 0, cycle = 0;
    task check_outputs;
        begin
            checks = checks + 1;
            if (acc !== m_acc[19:0] || a_out !== m_a[7:0] || b_out !== m_b[7:0]) begin
                errors = errors + 1;
                if (first_err_cycle < 0) first_err_cycle = cycle;
                if (errors <= 8)
                    $display("MISMATCH t=%0t cycle=%0d acc=%0d (exp %0d) a_out=%0d (exp %0d) b_out=%0d (exp %0d) | last inputs en=%b clr=%b a=%0d b=%0d",
                             $time, cycle, acc, m_acc, a_out, m_a, b_out, m_b, en, clr, a, b);
            end
        end
    endtask

    // ------------------------------------------------------- coverage
    // bins: control {clr,en} x4, operand sign (a<0,b<0) while accumulating x4,
    // corner -128*-128 accumulated, positive wrap, negative wrap, async reset mid-run
    integer cov_ctrl [0:3];
    integer cov_sign [0:3];
    integer cov_corner = 0, cov_reset_mid = 0;
    integer k;
    initial for (k = 0; k < 4; k = k + 1) begin cov_ctrl[k] = 0; cov_sign[k] = 0; end

    always @(posedge clk) if (rst_n) begin
        cov_ctrl[{clr, en}] = cov_ctrl[{clr, en}] + 1;
        if (en && !clr && a != 0 && b != 0) cov_sign[{a[7], b[7]}] = cov_sign[{a[7], b[7]}] + 1;
        if (en && !clr && a == -128 && b == -128) cov_corner = cov_corner + 1;
    end

    function integer bins_hit(input integer dummy);
        integer n, j;
        begin
            n = 0;
            for (j = 0; j < 4; j = j + 1) begin
                if (cov_ctrl[j] > 0) n = n + 1;
                if (cov_sign[j] > 0) n = n + 1;
            end
            if (cov_corner > 0)    n = n + 1;
            if (cov_ovf_pos > 0)   n = n + 1;
            if (cov_ovf_neg > 0)   n = n + 1;
            if (cov_reset_mid > 0) n = n + 1;
            bins_hit = n;
        end
    endfunction
    localparam N_BINS = 12;

    task report_coverage(input [8*8-1:0] phase);
        begin
            $display("COVERAGE phase=%0s cycle=%0d bins_hit=%0d/%0d", phase, cycle, bins_hit(0), N_BINS);
            $display("COV ctrl clr=0,en=0 %0d", cov_ctrl[0]);
            $display("COV ctrl clr=0,en=1 %0d", cov_ctrl[1]);
            $display("COV ctrl clr=1,en=0 %0d", cov_ctrl[2]);
            $display("COV ctrl clr=1,en=1 %0d", cov_ctrl[3]);
            $display("COV sign a+,b+ %0d", cov_sign[0]);
            $display("COV sign a+,b- %0d", cov_sign[1]);
            $display("COV sign a-,b+ %0d", cov_sign[2]);
            $display("COV sign a-,b- %0d", cov_sign[3]);
            $display("COV corner -128*-128 %0d", cov_corner);
            $display("COV wrap positive %0d", cov_ovf_pos);
            $display("COV wrap negative %0d", cov_ovf_neg);
            $display("COV reset mid-run %0d", cov_reset_mid);
        end
    endtask

    // ------------------------------------------------------ stimulus
    integer seed = 1, seed0 = 1, nrand = 2000, nbias = 200, i, r, first_err_cycle = -1;
    reg [1023:0] vcd;

    function signed [7:0] rand_operand(input integer dummy);
        integer pick;
        begin
            pick = $random(seed) & 32'h7fffffff;
            if (pick % 4 == 0)                       // 25%: corner values
                case ((pick / 4) % 5)
                    0: rand_operand = -8'sd128;
                    1: rand_operand = -8'sd1;
                    2: rand_operand = 8'sd0;
                    3: rand_operand = 8'sd1;
                    default: rand_operand = 8'sd127;
                endcase
            else
                rand_operand = $random(seed);        // 75%: uniform over [-128, 127]
        end
    endfunction

    // drive inputs on the falling edge, check after the rising edge
    task drive(input e, input c, input signed [7:0] x, input signed [7:0] y);
        begin
            @(negedge clk);
            check_outputs;                          // outputs of the previous posedge
            en = e; clr = c; a = x; b = y;
            cycle = cycle + 1;
            if (cycle % 25 == 0) $display("COVTRACE %0d %0d", cycle, bins_hit(0));
        end
    endtask

    task expect_acc(input integer value, input [8*24-1:0] what);
        begin
            @(negedge clk);
            if (acc !== value[19:0]) begin
                errors = errors + 1;
                $display("DIRECTED FAIL %0s: acc=%0d expected %0d", what, acc, value);
            end else
                $display("DIRECTED ok   %0s: acc=%0d", what, acc);
            en = 1'b0; clr = 1'b0;                  // idle for one cycle
        end
    endtask

    initial begin
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("nrand=%d", nrand)) nrand = 2000;
        if (!$value$plusargs("nbias=%d", nbias)) nbias = 200;
        if (!$value$plusargs("vcd=%s", vcd)) vcd = "tb_mac8.vcd";
        seed0 = seed;
        $dumpfile(vcd);
        $dumpvars(0, tb_mac8);
        $display("tb_mac8: seed=%0d nrand=%0d nbias=%0d", seed, nrand, nbias);

        // ---- phase 0: reset + directed tests (known answers)
        rst_n = 1'b0;
        repeat (2) @(negedge clk);
        rst_n = 1'b1;
        if (!$test$plusargs("nodirected")) begin
        drive(1, 0, 8'sd3, 8'sd4);        expect_acc(12, "3*4");
        drive(1, 0, -8'sd5, 8'sd7);       expect_acc(-23, "12 + (-5*7)");
        drive(0, 0, 8'sd100, 8'sd100);    expect_acc(-23, "en=0 holds");
        drive(1, 1, 8'sd9, 8'sd9);        expect_acc(0, "clr beats en");
        drive(1, 0, -8'sd128, -8'sd128);  expect_acc(16384, "-128*-128");
        drive(1, 0, 8'sd127, -8'sd128);   expect_acc(128, "16384 + 127*-128");
        // asynchronous reset in the middle of a cycle (not at a clock edge)
        #2 rst_n = 1'b0; #1;
        if (acc !== 0 || a_out !== 0 || b_out !== 0) begin
            errors = errors + 1; $display("DIRECTED FAIL async reset: acc=%0d", acc);
        end else begin
            cov_reset_mid = cov_reset_mid + 1; $display("DIRECTED ok   async reset clears outputs");
        end
        @(negedge clk) rst_n = 1'b1;
        end
        report_coverage("directed");

        // ---- phase 1: constrained random
        // en ~ 75%, clr ~ 3%, operands 25% corners / 75% uniform
        for (i = 0; i < nrand; i = i + 1) begin
            r = $random(seed) & 32'h7fffffff;
            drive((r % 100) < 75, ((r / 100) % 100) < 3, rand_operand(0), rand_operand(0));
        end
        report_coverage("random");

        // ---- phase 2: coverage-directed random (close the wrap-around holes)
        // no clears, en=1, operands biased to large same-sign then opposite-sign pairs
        for (i = 0; i < nbias; i = i + 1) begin
            r = $random(seed) & 32'h7fffffff;
            if (i < nbias / 2) drive(1, 0, -8'sd128 + (r % 4), -8'sd128 + ((r / 4) % 4));   // ~ +16000/cycle
            else               drive(1, 0, -8'sd128 + (r % 4),  8'sd127 - ((r / 4) % 4));   // ~ -16000/cycle
        end
        drive(0, 0, 8'sd0, 8'sd0);
        report_coverage("biased");

        $display("TB RESULT: %0s errors=%0d checks=%0d cycles=%0d coverage=%0d/%0d seed=%0d first_error_cycle=%0d",
                 (errors == 0) ? "PASS" : "FAIL", errors, checks, cycle, bins_hit(0), N_BINS, seed0,
                 first_err_cycle);
        $finish;
    end

    initial begin
        #10_000_000;
        $display("TB RESULT: FAIL (timeout)");
        $finish;
    end
endmodule
