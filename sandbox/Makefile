CFLAGS ?= -O2 -g
CFLAGS += -std=gnu17 -Wall -Wextra -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2 -fPIE
BUILD ?= $(HOME)/.local/share/travo/bin

$(BUILD)/cell: cell.c
	mkdir -p $(BUILD)
	$(CC) $(CFLAGS) -pie -Wl,-z,relro,-z,now $< -o $@
