// HIDDEN self-checking testbench for satadd8 (Week 11): exhaustive over all 65,536 input pairs.
`timescale 1ns/1ps
module tb_satadd8;
    reg  signed [7:0] a = 8'sd0, b = 8'sd0;
    wire signed [7:0] y;
    wire              ovf;
    reg  signed [7:0] exp_y = 8'sd0;
    reg               exp_ovf = 1'b0;
    integer full, i, j, errors = 0, checks = 0, seed = 1;
    reg [1023:0] vcd;

    satadd8 dut (.a(a), .b(b), .y(y), .ovf(ovf));

    initial begin
        if (!$value$plusargs("seed=%d", seed)) seed = 1;   // unused: the test is exhaustive
        if (!$value$plusargs("vcd=%s", vcd)) vcd = "tb_satadd8.vcd";
        $dumpfile(vcd); $dumpvars(0, tb_satadd8);
        $dumpoff;                                          // 65k vectors: keep the VCD tiny
        for (i = -128; i < 128; i = i + 1)
            for (j = -128; j < 128; j = j + 1) begin
                a = i; b = j;
                full = i + j;
                if (full > 127)       begin exp_y = 8'sd127;  exp_ovf = 1'b1; end
                else if (full < -128) begin exp_y = -8'sd128; exp_ovf = 1'b1; end
                else                  begin exp_y = full;     exp_ovf = 1'b0; end
                #1;
                checks = checks + 1;
                if (y !== exp_y || ovf !== exp_ovf) begin
                    errors = errors + 1;
                    if (errors <= 8)
                        $display("MISMATCH a=%0d b=%0d (a+b=%0d) y=%0d (exp %0d) ovf=%b (exp %b)",
                                 a, b, full, y, exp_y, ovf, exp_ovf);
                end
            end
        $display("TB RESULT: %0s errors=%0d checks=%0d cycles=0", errors ? "FAIL" : "PASS", errors, checks);
        $finish;
    end
endmodule
