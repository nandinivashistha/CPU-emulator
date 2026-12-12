#!/usr/bin/env python3
"""Tiny RV32I assembler.  Usage: python3 asm.py input.s output.bin"""
import re
import struct
import sys

ABI = ["zero","ra","sp","gp","tp","t0","t1","t2","s0","s1","a0","a1","a2","a3","a4","a5",
       "a6","a7","s2","s3","s4","s5","s6","s7","s8","s9","s10","s11","t3","t4","t5","t6"]
REGS = {name: n for n, name in enumerate(ABI)}
REGS.update({f"x{n}": n for n in range(32)})
REGS["fp"] = 8

R_TYPE = {"add": (0, 0x00), "sub": (0, 0x20), "sll": (1, 0), "slt": (2, 0), "sltu": (3, 0),
          "xor": (4, 0), "srl": (5, 0x00), "sra": (5, 0x20), "or": (6, 0), "and": (7, 0)}
I_ALU = {"addi": 0, "slti": 2, "sltiu": 3, "xori": 4, "ori": 6, "andi": 7}
SHIFT_I = {"slli": (1, 0x00), "srli": (5, 0x00), "srai": (5, 0x20)}
LOADS = {"lb": 0, "lh": 1, "lw": 2, "lbu": 4, "lhu": 5}
STORES = {"sb": 0, "sh": 1, "sw": 2}
BRANCHES = {"beq": 0, "bne": 1, "blt": 4, "bge": 5, "bltu": 6, "bgeu": 7}


class AsmError(Exception):
    pass


def reg(tok):
    tok = tok.strip()
    if tok not in REGS:
        raise AsmError(f"unknown register '{tok}'")
    return REGS[tok]


def num(tok):
    try:
        return int(tok.strip(), 0)
    except ValueError:
        raise AsmError(f"expected a number, got '{tok}'")


def check(imm, lo, hi, what):
    if not lo <= imm <= hi:
        raise AsmError(f"{what} {imm} out of range [{lo}, {hi}]")


# ---- encoders for the six RISC-V formats ----
def enc_r(f7, rs2, rs1, f3, rd, op):
    return (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op

def enc_i(imm, rs1, f3, rd, op):
    check(imm, -2048, 2047, "immediate")
    return ((imm & 0xfff) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op

def enc_s(imm, rs2, rs1, f3, op):
    check(imm, -2048, 2047, "offset")
    return (((imm >> 5) & 0x7f) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((imm & 0x1f) << 7) | op

def enc_b(imm, rs2, rs1, f3, op):
    check(imm, -4096, 4094, "branch offset")
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3f) << 25) | (rs2 << 20) | (rs1 << 15) \
        | (f3 << 12) | (((imm >> 1) & 0xf) << 8) | (((imm >> 11) & 1) << 7) | op

def enc_u(imm20, rd, op):
    return ((imm20 & 0xfffff) << 12) | (rd << 7) | op

def enc_j(imm, rd, op):
    check(imm, -(1 << 20), (1 << 20) - 2, "jump offset")
    return (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3ff) << 21) | (((imm >> 11) & 1) << 20) \
        | (((imm >> 12) & 0xff) << 12) | (rd << 7) | op


def parse_mem(tok):
    """'8(sp)' -> (8, reg number)"""
    m = re.fullmatch(r"\s*(-?\w*)\s*\(\s*(\w+)\s*\)\s*", tok)
    if not m:
        raise AsmError(f"bad memory operand '{tok}'")
    return (num(m.group(1)) if m.group(1) else 0), reg(m.group(2))


def expand_pseudo(mn, ops):
    """Rewrite pseudo-instructions into real ones (returns list of (mnemonic, operands))."""
    if mn == "nop":  return [("addi", ["zero", "zero", "0"])]
    if mn == "mv":   return [("addi", [ops[0], ops[1], "0"])]
    if mn == "not":  return [("xori", [ops[0], ops[1], "-1"])]
    if mn == "neg":  return [("sub", [ops[0], "zero", ops[1]])]
    if mn == "j":    return [("jal", ["zero", ops[0]])]
    if mn == "jal" and len(ops) == 1:   return [("jal", ["ra", ops[0]])]
    if mn == "jr":   return [("jalr", ["zero", ops[0], "0"])]
    if mn == "ret":  return [("jalr", ["zero", "ra", "0"])]
    if mn == "beqz": return [("beq", [ops[0], "zero", ops[1]])]
    if mn == "bnez": return [("bne", [ops[0], "zero", ops[1]])]
    if mn == "bgt":  return [("blt", [ops[1], ops[0], ops[2]])]
    if mn == "ble":  return [("bge", [ops[1], ops[0], ops[2]])]
    if mn == "bgtu": return [("bltu", [ops[1], ops[0], ops[2]])]
    if mn == "bleu": return [("bgeu", [ops[1], ops[0], ops[2]])]
    if mn == "li":
        val = num(ops[1])
        if -2048 <= val <= 2047:
            return [("addi", [ops[0], "zero", str(val)])]
        v32 = val & 0xffffffff
        lo = ((v32 & 0xfff) ^ 0x800) - 0x800          # sign-extended low 12 bits
        hi = ((v32 - lo) >> 12) & 0xfffff
        return [("lui", [ops[0], str(hi)]), ("addi", [ops[0], ops[0], str(lo)])]
    return [(mn, ops)]


def assemble(text):
    # ---- pass 1: strip comments, collect labels, expand pseudo-instructions ----
    labels, items, addr = {}, [], 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = re.split(r"[#;]", raw)[0].strip()
        while ":" in line:                               # label(s) at start of line
            label, line = line.split(":", 1)
            label = label.strip()
            if not re.fullmatch(r"[A-Za-z_]\w*", label):
                raise AsmError(f"line {lineno}: bad label '{label}'")
            labels[label] = addr
            line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        mn = parts[0].lower()
        ops = [o.strip() for o in parts[1].split(",")] if len(parts) > 1 else []
        try:
            for real_mn, real_ops in expand_pseudo(mn, ops):
                items.append((lineno, addr, real_mn, real_ops))
                addr += 4
        except (IndexError, AsmError) as e:
            raise AsmError(f"line {lineno}: {e or 'wrong number of operands'}")

    # ---- pass 2: encode ----
    def target(tok, here):
        return labels[tok] - here if tok in labels else num(tok)

    words = []
    for lineno, pc, mn, ops in items:
        try:
            if mn in R_TYPE:
                f3, f7 = R_TYPE[mn]
                w = enc_r(f7, reg(ops[2]), reg(ops[1]), f3, reg(ops[0]), 0x33)
            elif mn in I_ALU:
                w = enc_i(num(ops[2]), reg(ops[1]), I_ALU[mn], reg(ops[0]), 0x13)
            elif mn in SHIFT_I:
                f3, f7 = SHIFT_I[mn]
                sh = num(ops[2]); check(sh, 0, 31, "shift amount")
                w = (f7 << 25) | (sh << 20) | (reg(ops[1]) << 15) | (f3 << 12) | (reg(ops[0]) << 7) | 0x13
            elif mn in LOADS:
                off, base = parse_mem(ops[1])
                w = enc_i(off, base, LOADS[mn], reg(ops[0]), 0x03)
            elif mn in STORES:
                off, base = parse_mem(ops[1])
                w = enc_s(off, reg(ops[0]), base, STORES[mn], 0x23)
            elif mn in BRANCHES:
                w = enc_b(target(ops[2], pc), reg(ops[1]), reg(ops[0]), BRANCHES[mn], 0x63)
            elif mn == "lui":
                w = enc_u(num(ops[1]), reg(ops[0]), 0x37)
            elif mn == "auipc":
                w = enc_u(num(ops[1]), reg(ops[0]), 0x17)
            elif mn == "jal":
                w = enc_j(target(ops[1], pc), reg(ops[0]), 0x6f)
            elif mn == "jalr":
                if len(ops) == 2:                         # jalr rd, imm(rs1)
                    off, base = parse_mem(ops[1])
                    w = enc_i(off, base, 0, reg(ops[0]), 0x67)
                else:                                     # jalr rd, rs1, imm
                    w = enc_i(num(ops[2]), reg(ops[1]), 0, reg(ops[0]), 0x67)
            elif mn == "ecall":
                w = 0x00000073
            elif mn == "ebreak":
                w = 0x00100073
            else:
                raise AsmError(f"unknown instruction '{mn}'")
        except IndexError:
            raise AsmError(f"line {lineno}: wrong number of operands for '{mn}'")
        except AsmError as e:
            raise AsmError(f"line {lineno}: {e}")
        words.append(w & 0xffffffff)
    return words


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: asm.py input.s output.bin")
    try:
        out = assemble(open(sys.argv[1]).read())
    except AsmError as e:
        sys.exit(f"assembly error: {e}")
    with open(sys.argv[2], "wb") as f:
        for w in out:
            f.write(struct.pack("<I", w))
    print(f"assembled {len(out)} instructions -> {sys.argv[2]}")
