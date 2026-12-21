// Hidden reference implementation (never shown to the agent).
module fifo4_ref (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       wr_en,
    input  wire       rd_en,
    input  wire [7:0] din,
    output reg  [7:0] dout,
    output wire       full,
    output wire       empty,
    output reg  [2:0] count
);
    reg [7:0] mem [0:3];
    reg [1:0] wp, rp;
    wire do_wr = wr_en && !full;
    wire do_rd = rd_en && !empty;
    assign full  = (count == 3'd4);
    assign empty = (count == 3'd0);
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            wp <= 2'd0; rp <= 2'd0; count <= 3'd0; dout <= 8'd0;
        end else begin
            if (do_wr) begin mem[wp] <= din; wp <= wp + 2'd1; end
            if (do_rd) begin dout <= mem[rp]; rp <= rp + 2'd1; end
            count <= count + {2'd0, do_wr} - {2'd0, do_rd};
        end
endmodule
