CXXFLAGS ?= -O3 -g
CXXFLAGS += -std=c++20 -Wall -Wextra -mavx2 -mfma -mf16c -pthread
BUILD ?= $(HOME)/.local/share/travo/bin

$(BUILD)/travo-lm: main.cpp model.cpp tokenizer.cpp kernels.cpp model.h unicode.h Makefile
	mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) main.cpp model.cpp tokenizer.cpp kernels.cpp -o $@
