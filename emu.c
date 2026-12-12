/* RV32I CPU emulator - version 1
 * Implements the base integer instruction set (no multiply, no CSRs).
 * Usage: ./emu program.bin [--trace] [--regs]
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

#define MEM_SIZE   (1u << 20)        /* 1 MB of memory */
#define MAX_STEPS  10000000ULL       /* stop runaway programs */

typedef struct {
    uint32_t regs[32];   /* x0..x31 (x0 always reads as 0) */
    uint32_t pc;         /* program counter */
    uint8_t *mem;        /* byte-addressable memory */
    uint64_t instret;    /* instructions executed */
    int      halted;
    int      exit_code;
} CPU;

static const char *REG_NAMES[32] = {
    "zero","ra","sp","gp","tp","t0","t1","t2","s0","s1","a0","a1","a2","a3","a4","a5",
    "a6","a7","s2","s3","s4","s5","s6","s7","s8","s9","s10","s11","t3","t4","t5","t6"
};

static void fault(CPU *c, const char *msg, uint32_t value) {
    fprintf(stderr, "FAULT at pc=0x%08x: %s (0x%08x)\n", c->pc, msg, value);
    c->halted = 1;
    c->exit_code = -1;
}

static uint32_t mem_read(CPU *c, uint32_t addr, int size) {
    if ((uint64_t)addr + size > MEM_SIZE) { fault(c, "load out of bounds", addr); return 0; }
    uint32_t v = 0;
    memcpy(&v, c->mem + addr, size);      /* host is little-endian, like RISC-V */
    return v;
}

static void mem_write(CPU *c, uint32_t addr, uint32_t value, int size) {
    if ((uint64_t)addr + size > MEM_SIZE) { fault(c, "store out of bounds", addr); return; }
    memcpy(c->mem + addr, &value, size);
}

static int32_t sext(uint32_t value, int bits) {      /* sign-extend a 'bits'-wide value */
    uint32_t m = 1u << (bits - 1);
    return (int32_t)((value ^ m) - m);
}

/* Execute one instruction: fetch, decode, execute */
static void step(CPU *c, int trace) {
    uint32_t pc = c->pc;
    if (pc % 4 != 0 || (uint64_t)pc + 4 > MEM_SIZE) { fault(c, "bad instruction fetch", pc); return; }

    /* ---- FETCH ---- */
    uint32_t i;
    memcpy(&i, c->mem + pc, 4);

    /* ---- DECODE: slice the 32 bits into fields ---- */
    uint32_t opcode = i & 0x7f;
    uint32_t rd     = (i >> 7)  & 31;
    uint32_t f3     = (i >> 12) & 7;
    uint32_t rs1    = (i >> 15) & 31;
    uint32_t rs2    = (i >> 20) & 31;
    uint32_t f7     = i >> 25;

    /* The five immediate formats (bits are scattered, so we reassemble them) */
    int32_t imm_i = (int32_t)i >> 20;
    int32_t imm_s = ((int32_t)(i & 0xfe000000) >> 20) | ((i >> 7) & 0x1f);
    int32_t imm_b = ((int32_t)(i & 0x80000000) >> 19) | ((i & 0x80) << 4)
                  | ((i >> 20) & 0x7e0) | ((i >> 7) & 0x1e);
    uint32_t imm_u = i & 0xfffff000;
    int32_t imm_j = ((int32_t)(i & 0x80000000) >> 11) | (i & 0xff000)
                  | ((i >> 9) & 0x800) | ((i >> 20) & 0x7fe);

    uint32_t a = c->regs[rs1], b = c->regs[rs2];
    uint32_t next = pc + 4, result = 0;
    int writes = 0;
    const char *name = "?";

    /* ---- EXECUTE ---- */
    switch (opcode) {
    case 0x37: name = "lui";   result = imm_u;      writes = 1; break;
    case 0x17: name = "auipc"; result = pc + imm_u; writes = 1; break;
    case 0x6f: name = "jal";   result = pc + 4; next = pc + imm_j; writes = 1; break;
    case 0x67: name = "jalr";  result = pc + 4; next = (a + imm_i) & ~1u; writes = 1; break;

    case 0x63: {                                    /* conditional branches */
        int taken = 0;
        switch (f3) {
        case 0: name = "beq";  taken = (a == b); break;
        case 1: name = "bne";  taken = (a != b); break;
        case 4: name = "blt";  taken = ((int32_t)a <  (int32_t)b); break;
        case 5: name = "bge";  taken = ((int32_t)a >= (int32_t)b); break;
        case 6: name = "bltu"; taken = (a <  b); break;
        case 7: name = "bgeu"; taken = (a >= b); break;
        default: fault(c, "illegal branch", i); return;
        }
        if (taken) next = pc + imm_b;
        break;
    }
    case 0x03: {                                    /* loads */
        uint32_t addr = a + imm_i;
        writes = 1;
        switch (f3) {
        case 0: name = "lb";  result = sext(mem_read(c, addr, 1), 8);  break;
        case 1: name = "lh";  result = sext(mem_read(c, addr, 2), 16); break;
        case 2: name = "lw";  result = mem_read(c, addr, 4); break;
        case 4: name = "lbu"; result = mem_read(c, addr, 1); break;
        case 5: name = "lhu"; result = mem_read(c, addr, 2); break;
        default: fault(c, "illegal load", i); return;
        }
        break;
    }
    case 0x23: {                                    /* stores */
        uint32_t addr = a + imm_s;
        switch (f3) {
        case 0: name = "sb"; mem_write(c, addr, b, 1); break;
        case 1: name = "sh"; mem_write(c, addr, b, 2); break;
        case 2: name = "sw"; mem_write(c, addr, b, 4); break;
        default: fault(c, "illegal store", i); return;
        }
        break;
    }
    case 0x13: {                                    /* ALU with immediate */
        uint32_t shamt = rs2;                       /* shift amount sits in the rs2 field */
        writes = 1;
        switch (f3) {
        case 0: name = "addi";  result = a + imm_i; break;
        case 2: name = "slti";  result = ((int32_t)a < imm_i); break;
        case 3: name = "sltiu"; result = (a < (uint32_t)imm_i); break;
        case 4: name = "xori";  result = a ^ imm_i; break;
        case 6: name = "ori";   result = a | imm_i; break;
        case 7: name = "andi";  result = a & imm_i; break;
        case 1: name = "slli";  result = a << shamt; break;
        case 5:
            if (f7 & 0x20) { name = "srai"; result = (uint32_t)((int32_t)a >> shamt); }
            else           { name = "srli"; result = a >> shamt; }
            break;
        }
        break;
    }
    case 0x33: {                                    /* ALU register-register */
        writes = 1;
        switch (f3) {
        case 0:
            if (f7 == 0x20) { name = "sub"; result = a - b; }
            else            { name = "add"; result = a + b; }
            break;
        case 1: name = "sll";  result = a << (b & 31); break;
        case 2: name = "slt";  result = ((int32_t)a < (int32_t)b); break;
        case 3: name = "sltu"; result = (a < b); break;
        case 4: name = "xor";  result = a ^ b; break;
        case 5:
            if (f7 == 0x20) { name = "sra"; result = (uint32_t)((int32_t)a >> (b & 31)); }
            else            { name = "srl"; result = a >> (b & 31); }
            break;
        case 6: name = "or";   result = a | b; break;
        case 7: name = "and";  result = a & b; break;
        }
        break;
    }
    case 0x73:                                      /* ecall / ebreak */
        if (i == 0x00000073) {
            name = "ecall";
            switch (c->regs[17]) {                  /* a7 selects the service */
            case 1:  printf("%d", (int32_t)c->regs[10]); break;   /* print integer */
            case 11: putchar((int)(c->regs[10] & 0xff)); break;   /* print character */
            case 10: c->halted = 1; c->exit_code = (int)c->regs[10]; break;  /* exit */
            default: fault(c, "unknown ecall", c->regs[17]); return;
            }
        } else if (i == 0x00100073) {
            name = "ebreak"; c->halted = 1;
        } else { fault(c, "unsupported system instruction", i); return; }
        break;
    default:
        fault(c, "illegal instruction", i);
        return;
    }

    /* ---- WRITE BACK ---- */
    if (writes && rd != 0) c->regs[rd] = result;
    c->regs[0] = 0;                                 /* x0 is hardwired to zero */

    if (trace) {
        fprintf(stderr, "pc=0x%08x  instr=0x%08x  %-6s", pc, i, name);
        if (writes && rd != 0) fprintf(stderr, " %s <- 0x%08x (%d)", REG_NAMES[rd], result, (int32_t)result);
        if (next != pc + 4)    fprintf(stderr, "  [jump to 0x%08x]", next);
        fprintf(stderr, "\n");
    }
    c->pc = next;
    c->instret++;
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: %s program.bin [--trace] [--regs]\n", argv[0]); return 2; }
    int trace = 0, dump = 0;
    for (int k = 2; k < argc; k++) {
        if (!strcmp(argv[k], "--trace")) trace = 1;
        if (!strcmp(argv[k], "--regs"))  dump = 1;
    }

    CPU cpu;
    memset(&cpu, 0, sizeof cpu);
    cpu.mem = calloc(MEM_SIZE, 1);
    if (!cpu.mem) return 1;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("open program"); return 1; }
    size_t n = fread(cpu.mem, 1, MEM_SIZE, f);
    fclose(f);
    fprintf(stderr, "[emu] loaded %zu bytes\n", n);

    cpu.pc = 0;
    cpu.regs[2] = MEM_SIZE;                         /* sp = top of memory */

    while (!cpu.halted && cpu.instret < MAX_STEPS) step(&cpu, trace);
    if (!cpu.halted) fprintf(stderr, "[emu] stopped: step limit reached\n");

    fprintf(stderr, "[emu] %llu instructions executed, exit code %d\n",
            (unsigned long long)cpu.instret, cpu.exit_code);
    if (dump) {
        for (int r = 0; r < 32; r++)
            fprintf(stderr, "x%-2d %-4s = 0x%08x%s", r, REG_NAMES[r], cpu.regs[r], (r % 4 == 3) ? "\n" : "   ");
    }
    free(cpu.mem);
    return cpu.exit_code < 0 ? 1 : 0;
}
