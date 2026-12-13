// popcount32: number of set bits in a 32-bit word, registered (latency 1 cycle).
module popcount32 (
    input  logic        clk,
    input  logic        rst,
    input  logic        in_valid,
    input  logic [31:0] in_x,
    output logic        out_valid,
    output logic [5:0]  out_count
);
    logic [5:0] sum;
    always_comb begin
        sum = '0;
        for (int i = 0; i < 32; i++) sum = sum + {5'd0, in_x[i]};
    end
    always_ff @(posedge clk) begin
        if (rst) begin
            out_valid <= 1'b0;
            out_count <= '0;
        end else begin
            out_valid <= in_valid;
            out_count <= sum;
        end
    end
endmodule
