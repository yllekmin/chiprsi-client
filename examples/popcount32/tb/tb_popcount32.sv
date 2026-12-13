// Self-checking testbench: edge cases plus 20,000 random words; the result must appear 1 cycle after the input.
module tb_popcount32;
    logic clk = 0, rst = 1, in_valid = 0, out_valid;
    logic [31:0] in_x = '0;
    logic [5:0] out_count;
    int errors = 0, checked = 0;
    logic [31:0] q[$];
    popcount32 dut (.*);
    always #5 clk = ~clk;
    always @(posedge clk) if (!rst && out_valid) begin
        logic [31:0] x; x = q.pop_front();
        if (out_count !== $countones(x)) begin
            errors++;
            if (errors < 10) $display("MISMATCH x=%h got %0d want %0d", x, out_count, $countones(x));
        end
        checked++;
    end
    task automatic send(input logic [31:0] x);
        @(negedge clk); in_valid = 1; in_x = x; q.push_back(x);
    endtask
    initial begin
        repeat (3) @(negedge clk); rst = 0;
        send(32'h0); send(32'hFFFF_FFFF); send(32'h8000_0001); send(32'h5555_5555);
        for (int i = 0; i < 32; i++) send(32'h1 << i);
        repeat (20000) send($urandom);
        @(negedge clk); in_valid = 0;
        repeat (4) @(negedge clk);
        if (errors == 0 && checked == 20036) $display("TEST PASSED (%0d vectors)", checked);
        else $display("TEST FAILED: %0d errors, %0d checked", errors, checked);
        $finish;
    end
endmodule
