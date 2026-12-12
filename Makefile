CC = gcc
CFLAGS = -O2 -Wall -Wextra

emu: emu.c
	$(CC) $(CFLAGS) -o emu emu.c

test: emu
	python3 test.py

clean:
	rm -rf emu build
