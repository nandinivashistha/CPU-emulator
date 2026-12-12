# RV32I CPU Emulator and Assembler

A small RISC-V (RV32I) CPU emulator written in C, with a two-pass assembler in Python.
Built to understand how a processor fetches, decodes and executes instructions.

## Features
- Full RV32I base integer instruction set: arithmetic and logic, shifts, loads and stores
  (byte, halfword, word, with sign or zero extension), branches, `jal`/`jalr`, `lui`/`auipc`
- Decodes all five immediate formats (I, S, B, U, J)
- 32 registers (`x0` hardwired to zero), 1 MB byte-addressable memory
- `ecall` services: print integer, print character, exit
- `--trace` mode prints every executed instruction and the register it changed
- Python assembler with labels and common pseudo-instructions (`li`, `mv`, `j`, `ret`, `beqz`, `bnez`, `bgt`, `ble`, ...)
- Automated tests that run four sample programs and compare their output

## Project layout
| File | Purpose |
|---|---|
| `emu.c` | The CPU: fetch, decode, execute, write-back |
| `asm.py` | Assembler: text assembly to machine code (`.bin`) |
| `test.py` | Assembles and runs each program, checks the output |
| `Makefile` | `make` builds the emulator, `make test` runs the tests |
| `programs/` | Sample programs: Fibonacci, factorial, bubble sort, edge cases |

## Build and run
Requires `gcc`, `make` and Python 3 (Linux, macOS, or WSL on Windows).

```
make
make test
python3 asm.py programs/fib.s fib.bin
./emu fib.bin
./emu fib.bin --trace
```

Without `make` (for example Windows with MinGW):
```
gcc -O2 -o emu.exe emu.c
python asm.py programs\fib.s fib.bin
emu.exe fib.bin --trace
```

Options: `--trace` prints each instruction, `--regs` dumps the registers at the end.

## Example trace
```
pc=0x00000000  instr=0x00000293  addi   t0 <- 0x00000000 (0)
pc=0x00000004  instr=0x00100313  addi   t1 <- 0x00000001 (1)
pc=0x00000008  instr=0x00a00393  addi   t2 <- 0x0000000a (10)
```

## Syscalls (`ecall`, service number in `a7`)
| a7 | Action |
|---|---|
| 1 | Print integer in `a0` |
| 11 | Print character in `a0` |
| 10 | Exit |

## Limitations
- No multiply/divide (M extension), no compressed instructions, no CSRs or interrupts
- No privilege modes, caches, or pipeline model: it is a functional emulator, not a timing simulator
- Misaligned instruction fetches fault; execution stops after 10 million instructions

## Possible next steps
M extension, a 5-stage pipeline model with hazard counting, a cache model, and running programs compiled with a RISC-V GCC toolchain.
