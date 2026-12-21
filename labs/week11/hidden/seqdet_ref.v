// Hidden reference implementation (never shown to the agent).
// Mealy-style 3-state FSM with a registered output (= Moore timing).
module seqdet_ref (
    input  wire clk,
    input  wire rst_n,
    input  wire din,
    output reg  det
);
    localparam S0 = 2'd0, S1 = 2'd1, S10 = 2'd2;   // seen nothing / "1" / "10"
    reg [1:0] st;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin st <= S0; det <= 1'b0; end
        else begin
            det <= (st == S10) && din;
            case (st)
                S0:      st <= din ? S1 : S0;
                S1:      st <= din ? S1 : S10;
                S10:     st <= din ? S1 : S0;          // overlap: "101" ends in "1"
                default: st <= S0;
            endcase
        end
endmodule
